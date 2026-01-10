"""Component lifecycle: dated fleet history per component line.

Events are quantities, not serial numbers: a yard acquires 500
tubes, commissions them, refurbishes 80, retires 40. The record
answers how old the fleet is and what replacement capital is
coming; it deliberately does not move stock pools. Purchasing
receipts and stock adjustments own ``stock_total``; retiring units
here is the planning record, writing stock off is the pool record,
and reports reconcile the two instead of merging them silently.

Coherence rules, enforced inside the recording transaction:

* history is chronological -- an event cannot predate the latest
  recorded event for the component, so the past is append-only;
* commissioned units cannot exceed acquired units once any
  acquisition is recorded (a commissioned opening balance with no
  acquisition is allowed for fleets that predate the record);
* retired units cannot exceed the effective fleet (the larger of
  acquired and commissioned) less units already retired;
* refurbished units must be in service: effective fleet less
  retired, per event (the same unit may be refurbished twice).
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.components import component_row
from standfast.errors import ConflictError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
)

EVENT_KINDS = ("acquired", "commissioned", "refurbished", "retired")
MAX_EXPECTED_LIFE_YEARS = 100


def fleet_quantities(conn: sqlite3.Connection, component_id: int) -> Row:
    """Event totals for one component, with the derived fleet size."""
    row = fetch_required(
        conn,
        "SELECT"
        " COALESCE(SUM(CASE WHEN kind = 'acquired' THEN quantity END), 0) AS acquired,"
        " COALESCE(SUM(CASE WHEN kind = 'commissioned' THEN quantity END), 0)"
        "   AS commissioned,"
        " COALESCE(SUM(CASE WHEN kind = 'refurbished' THEN quantity END), 0)"
        "   AS refurbished,"
        " COALESCE(SUM(CASE WHEN kind = 'retired' THEN quantity END), 0) AS retired,"
        " COUNT(*) AS event_count,"
        " MIN(occurred_on) AS first_event_on,"
        " MAX(occurred_on) AS last_event_on,"
        " MIN(CASE WHEN kind IN ('acquired', 'commissioned') THEN occurred_on END)"
        "   AS in_service_since"
        " FROM component_lifecycle_events WHERE component_id = ?",
        (component_id,),
    )
    acquired = int(row["acquired"])
    commissioned = int(row["commissioned"])
    retired = int(row["retired"])
    effective = max(acquired, commissioned)
    return {
        "acquired_quantity": acquired,
        "commissioned_quantity": commissioned,
        "refurbished_quantity": int(row["refurbished"]),
        "retired_quantity": retired,
        "effective_fleet_quantity": effective,
        "in_service_quantity": effective - retired,
        "event_count": int(row["event_count"]),
        "first_event_on": row["first_event_on"],
        "last_event_on": row["last_event_on"],
        "in_service_since": row["in_service_since"],
    }


def _event_row(conn: sqlite3.Connection, event_id: int) -> Row:
    return fetch_required(
        conn,
        "SELECT e.*, c.sku FROM component_lifecycle_events e"
        " JOIN components c ON c.id = e.component_id WHERE e.id = ?",
        (event_id,),
    )


def record_lifecycle_event(
    db: Database,
    *,
    actor: str,
    sku: str,
    kind: str,
    quantity: int,
    occurred_on: date,
    unit_cost_cents: int | None = None,
    supplier_name: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_kind = require_choice(kind, EVENT_KINDS, field="lifecycle event kind")
    require_positive_int(quantity, field="quantity")
    if unit_cost_cents is not None:
        require_non_negative_cents(unit_cost_cents, field="unit cost")
    clean_supplier = optional_text(supplier_name, field="supplier name")
    if clean_supplier is not None and clean_kind != "acquired":
        raise ValidationError(
            "supplier name only applies to acquired events",
            code="lifecycle_supplier_not_acquired",
        )
    with db.transaction() as conn:
        component = component_row(conn, clean_sku)
        component_id = int(component["id"])
        fleet = fleet_quantities(conn, component_id)
        last = fleet["last_event_on"]
        if last is not None and occurred_on < date.fromisoformat(str(last)):
            raise ConflictError(
                f"lifecycle history for {clean_sku} already reaches {last}; "
                f"an event on {occurred_on.isoformat()} would rewrite it",
                code="lifecycle_event_out_of_order",
            )
        acquired = int(fleet["acquired_quantity"])
        commissioned = int(fleet["commissioned_quantity"])
        effective = int(fleet["effective_fleet_quantity"])
        in_service = int(fleet["in_service_quantity"])
        if clean_kind == "commissioned" and acquired > 0 and commissioned + quantity > acquired:
            raise ConflictError(
                f"commissioning {quantity} more {clean_sku} exceeds the "
                f"{acquired} acquired ({commissioned} already commissioned)",
                code="lifecycle_commission_exceeds_acquired",
            )
        if clean_kind == "retired" and quantity > in_service:
            raise ConflictError(
                f"retiring {quantity} {clean_sku} exceeds the {in_service} "
                "unit(s) in service on the lifecycle record",
                code="lifecycle_retire_exceeds_fleet",
            )
        if clean_kind == "refurbished" and quantity > in_service:
            raise ConflictError(
                f"refurbishing {quantity} {clean_sku} exceeds the {in_service} "
                "unit(s) in service on the lifecycle record",
                code="lifecycle_refurbish_exceeds_fleet",
            )
        cursor = conn.execute(
            "INSERT INTO component_lifecycle_events (component_id, kind, quantity,"
            " occurred_on, unit_cost_cents, supplier_name, notes, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                component_id,
                clean_kind,
                quantity,
                occurred_on.isoformat(),
                unit_cost_cents,
                clean_supplier,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        event_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "lifecycle.record",
            "component",
            component_id,
            {
                "sku": clean_sku,
                "kind": clean_kind,
                "quantity": quantity,
                "occurred_on": occurred_on.isoformat(),
                "unit_cost_cents": unit_cost_cents,
                "effective_fleet_before": effective,
            },
        )
        return _event_row(conn, event_id)


def set_expected_life(db: Database, *, actor: str, sku: str, years: int) -> Row:
    """Set the planning life for a line; zero clears it to unrecorded."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    if not 0 <= years <= MAX_EXPECTED_LIFE_YEARS:
        raise ValidationError(
            f"expected life must be 0-{MAX_EXPECTED_LIFE_YEARS} years: {years}",
            code="expected_life_invalid",
        )
    with db.transaction() as conn:
        component = component_row(conn, clean_sku)
        conn.execute(
            "UPDATE components SET expected_life_years = ? WHERE id = ?",
            (years, component["id"]),
        )
        db.audit(
            conn,
            actor,
            "lifecycle.expected_life",
            "component",
            int(component["id"]),
            {
                "sku": clean_sku,
                "from_years": int(component["expected_life_years"]),
                "to_years": years,
            },
        )
        updated = component_row(conn, clean_sku)
        return _lifecycle_record(conn, updated)


def component_lifecycle(db: Database, sku: str) -> Row:
    """One component's lifecycle record: fleet totals plus its events."""
    clean_sku = require_sku(sku)
    with db.read() as conn:
        return _lifecycle_record(conn, component_row(conn, clean_sku))


def _lifecycle_record(conn: sqlite3.Connection, component: Row) -> Row:
    fleet = fleet_quantities(conn, int(component["id"]))
    events = fetch_all(
        conn,
        "SELECT * FROM component_lifecycle_events WHERE component_id = ? ORDER BY occurred_on, id",
        (component["id"],),
    )
    return {
        "component_id": int(component["id"]),
        "sku": component["sku"],
        "name": component["name"],
        "category": component["category"],
        "status": component["status"],
        "stock_total": int(component["stock_total"]),
        "stock_lost": int(component["stock_lost"]),
        "replacement_cost_cents": int(component["replacement_cost_cents"]),
        "expected_life_years": int(component["expected_life_years"]),
        **fleet,
        "events": events,
    }


def list_lifecycle_events(
    db: Database,
    *,
    sku: str | None = None,
    kind: str | None = None,
    limit: int = 200,
) -> list[Row]:
    if kind is not None:
        require_choice(kind, EVENT_KINDS, field="lifecycle event kind")
    if not 1 <= limit <= 1000:
        raise ValidationError("limit must be between 1 and 1000", code="limit_invalid")
    clean_sku = require_sku(sku) if sku is not None else None
    with db.read() as conn:
        if clean_sku is not None:
            component_row(conn, clean_sku)
        return fetch_all(
            conn,
            "SELECT e.*, c.sku FROM component_lifecycle_events e"
            " JOIN components c ON c.id = e.component_id"
            " WHERE (? IS NULL OR c.sku = ?) AND (? IS NULL OR e.kind = ?)"
            " ORDER BY e.occurred_on, e.id LIMIT ?",
            (clean_sku, clean_sku, kind, kind, limit),
        )


def lifecycle_event_exists(conn: sqlite3.Connection, component_id: int) -> bool:
    row = fetch_one(
        conn,
        "SELECT 1 AS present FROM component_lifecycle_events WHERE component_id = ? LIMIT 1",
        (component_id,),
    )
    return row is not None

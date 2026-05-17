"""Dismantle plans: strike sequence and component recovery.

A dismantle plan mirrors an erection plan in reverse. Steps
sequence the strike (guardrails first, foundation last) with
exact basis-point weights through the shared plan-step core.
Recovery lines snapshot the hire's outstanding quantities when
the plan is created -- issued is quantity minus returned,
damaged and lost already recorded -- and forecast defaults to
that outstanding figure. Recording the actual recovered,
damaged and lost split is checked against the snapshot:
accounted units never exceed issued units, and the variance
against forecast is exact arithmetic stated on every line.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError
from standfast.hires import hire_row
from standfast.plan_steps import decorate_plan, fetch_step, fetch_steps
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_date_range,
    require_status,
    require_text,
)

PLAN_STATUSES = ("draft", "active", "completed", "cancelled")
STEP_KINDS = (
    "guardrails",
    "boards",
    "ties",
    "bracing",
    "lifts",
    "standards",
    "base",
    "foundation",
    "inspection",
    "handover",
    "other",
)
STEP_STATUSES = ("pending", "in_progress", "completed", "skipped")
# Erection kind -> dismantle kind when reversing a build sequence.
_REVERSE_KIND = {
    "foundation": "foundation",
    "base": "base",
    "standards": "standards",
    "lifts": "lifts",
    "bracing": "bracing",
    "ties": "ties",
    "boards": "boards",
    "guardrails": "guardrails",
    "inspection": "inspection",
    "handover": "handover",
    "other": "other",
}
_DISMANTLABLE = ("on_hire", "off_hired")

_LINKS = {
    "site_id": ("sites", "site", "site_not_found"),
    "crew_id": ("crews", "crew", "crew_not_found"),
    "vehicle_id": ("vehicles", "vehicle", "vehicle_not_found"),
}


def _require_link(conn: sqlite3.Connection, field: str, value: int | None) -> None:
    if value is None:
        return
    table, label, code = _LINKS[field]
    require_row(
        conn,
        f"SELECT id FROM {table} WHERE id = ?",  # noqa: S608
        (value,),
        f"{label} {value} does not exist",
        code=code,
    )


def _decorate_recovery(lines: list[Row]) -> list[Row]:
    for line in lines:
        if line["recovered_quantity"] is None:
            line["accounted_quantity"] = None
            line["variance_quantity"] = None
            line["shortfall_quantity"] = None
        else:
            accounted = (
                int(line["recovered_quantity"])
                + int(line["damaged_quantity"])
                + int(line["lost_quantity"])
            )
            line["accounted_quantity"] = accounted
            line["variance_quantity"] = int(line["recovered_quantity"]) - int(
                line["forecast_quantity"]
            )
            line["shortfall_quantity"] = int(line["issued_quantity"]) - accounted
    return lines


def plan_row(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    row = require_row(
        conn,
        "SELECT p.*, h.reference AS hire_reference, h.status AS hire_status,"
        " h.customer_id, c.name AS customer_name"
        " FROM dismantle_plans p"
        " JOIN hires h ON h.id = p.hire_id"
        " JOIN customers c ON c.id = h.customer_id"
        " WHERE p.id = ?",
        (plan_id,),
        f"dismantle plan {plan_id} does not exist",
        code="dismantle_plan_not_found",
    )
    decorate_plan(row, fetch_steps(conn, "dismantle_steps", plan_id), as_of=as_of)
    row["recovery_lines"] = _decorate_recovery(
        fetch_all(
            conn,
            "SELECT r.*, c.sku, c.name AS component_name"
            " FROM dismantle_recovery_lines r"
            " JOIN components c ON c.id = r.component_id"
            " WHERE r.plan_id = ? ORDER BY c.sku",
            (plan_id,),
        )
    )
    row["recovery"] = _recovery_totals(row["recovery_lines"])
    return row


def _recovery_totals(lines: list[Row]) -> Row:
    recorded = [line for line in lines if line["recovered_quantity"] is not None]
    return {
        "lines": len(lines),
        "recorded_lines": len(recorded),
        "issued_quantity": sum(int(line["issued_quantity"]) for line in lines),
        "forecast_quantity": sum(int(line["forecast_quantity"]) for line in lines),
        "recovered_quantity": sum(int(line["recovered_quantity"]) for line in recorded),
        "damaged_quantity": sum(int(line["damaged_quantity"]) for line in recorded),
        "lost_quantity": sum(int(line["lost_quantity"]) for line in recorded),
        "variance_quantity": sum(int(line["variance_quantity"]) for line in recorded),
        "shortfall_quantity": sum(int(line["shortfall_quantity"]) for line in recorded),
    }


def step_row(conn: sqlite3.Connection, step_id: int) -> Row:
    return fetch_step(
        conn, "dismantle_steps", step_id, label="dismantle", code="dismantle_step_not_found"
    )


def create_plan(
    db: Database,
    *,
    actor: str,
    name: str,
    hire_id: int,
    planned_start: date,
    planned_end: date,
    erection_plan_id: int | None = None,
    site_id: int | None = None,
    crew_id: int | None = None,
    vehicle_id: int | None = None,
    notes: str | None = None,
    as_of: date | None = None,
) -> Row:
    """Draft a dismantle plan, snapshotting outstanding quantities."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="plan name")
    require_date_range(
        planned_start, planned_end, start_field="planned start", end_field="planned end"
    )
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            _DISMANTLABLE,
            f"hire {hire['reference']} is {hire['status']}; dismantle plans"
            " need an on-hire or off-hired hire",
            code="dismantle_hire_not_live",
        )
        if erection_plan_id is not None:
            erection = require_row(
                conn,
                "SELECT id, hire_id FROM erection_plans WHERE id = ?",
                (erection_plan_id,),
                f"erection plan {erection_plan_id} does not exist",
                code="erection_plan_not_found",
            )
            if erection["hire_id"] is not None and int(erection["hire_id"]) != hire_id:
                raise ConflictError(
                    "erection plan belongs to a different hire than the dismantle plan",
                    code="dismantle_erection_hire_mismatch",
                )
        for field, value in (
            ("site_id", site_id),
            ("crew_id", crew_id),
            ("vehicle_id", vehicle_id),
        ):
            _require_link(conn, field, value)
        cursor = conn.execute(
            "INSERT INTO dismantle_plans (reference, name, hire_id, erection_plan_id,"
            " site_id, crew_id, vehicle_id, planned_start, planned_end, notes,"
            " created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                hire_id,
                erection_plan_id,
                site_id,
                crew_id,
                vehicle_id,
                planned_start.isoformat(),
                planned_end.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        plan_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "dismantle_plans", plan_id, "DIS")
        lines = fetch_all(
            conn,
            "SELECT component_id, quantity - returned_quantity - damaged_quantity"
            " - lost_quantity AS outstanding FROM hire_lines WHERE hire_id = ?"
            " ORDER BY component_id",
            (hire_id,),
        )
        for line in lines:
            outstanding = int(line["outstanding"])
            conn.execute(
                "INSERT INTO dismantle_recovery_lines (plan_id, component_id,"
                " issued_quantity, forecast_quantity, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (plan_id, line["component_id"], outstanding, outstanding, db.now_iso()),
            )
        db.audit(
            conn,
            actor,
            "dismantle.plan_create",
            "dismantle_plan",
            plan_id,
            {"reference": reference, "hire_id": hire_id, "recovery_lines": len(lines)},
        )
        return plan_row(conn, plan_id, as_of=as_of or date.today())


def get_plan(db: Database, plan_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return plan_row(conn, plan_id, as_of=as_of or date.today())


def list_plans(
    db: Database,
    *,
    status: str | None = None,
    hire_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    plans = filtered_rows(
        db,
        "SELECT id FROM dismantle_plans",
        filters={
            "status = ?": choice_or_none(status, PLAN_STATUSES, field="plan status"),
            "hire_id = ?": hire_id,
        },
        suffix=" ORDER BY planned_start, id",
    )
    with db.read() as conn:
        return [plan_row(conn, int(plan["id"]), as_of=effective) for plan in plans]

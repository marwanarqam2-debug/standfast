"""Deliveries, collections and inter-yard transfers: planning the trip.

A delivery is one vehicle movement of components:

* **delivery** -- from a yard to a hire site. Planned against a
  reserved hire (lines default to the hire lines) or an on-hire hire
  topping up (lines default to what is still outstanding).
* **collection** -- from an on-hire hire back to a yard. Lines default
  to the outstanding quantities, so the trip is linked to the return
  it will bring back.
* **transfer** -- between two yards, no hire; lines are explicit.

Planning snapshots the tariff and computes the charge (see
:mod:`standfast.transport_charges`), checks the vehicle and driver are
usable, and -- in the same transaction -- that neither is promised to
an overlapping job or delivery. Loading, dispatch and proof of
delivery live in :mod:`standfast.delivery_lifecycle`; payload maths in
:mod:`standfast.delivery_load`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date

from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.fleet import check_driver_licence
from standfast.jobs import check_crew_vehicle
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.transport_charges import Tariff, calculate_charge, format_distance_km
from standfast.validate import (
    optional_text,
    parse_time,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_time_range,
)
from standfast.yards import require_active_yard

DELIVERY_KINDS = ("delivery", "collection", "transfer")
DELIVERY_STATUSES = ("planned", "loaded", "in_transit", "delivered", "failed", "cancelled")
LIVE_DELIVERY_STATUSES = ("planned", "loaded", "in_transit")

# Which diary job kinds a delivery kind may be attached to.
JOB_KINDS_FOR_DELIVERY: dict[str, tuple[str, ...]] = {
    "delivery": ("deliver", "erect"),
    "collection": ("collect", "dismantle"),
    "transfer": ("deliver", "collect", "repair"),
}

_DELIVERY_COLUMNS = (
    "SELECT d.*, h.reference AS hire_reference, h.customer_id,"
    " c.name AS customer_name, s.name AS site_name,"
    " v.registration AS vehicle_registration, v.payload_kg AS vehicle_payload_kg,"
    " v.volume_litres AS vehicle_volume_litres,"
    " m.name AS driver_name, m.crew_id AS driver_crew_id, cr.name AS driver_crew_name,"
    " fy.name AS from_yard_name, ty.name AS to_yard_name, j.reference AS job_reference"
)
_DELIVERY_FROM = (
    " FROM deliveries d"
    " LEFT JOIN hires h ON h.id = d.hire_id"
    " LEFT JOIN customers c ON c.id = h.customer_id"
    " LEFT JOIN sites s ON s.id = h.site_id"
    " LEFT JOIN vehicles v ON v.id = d.vehicle_id"
    " LEFT JOIN crew_members m ON m.id = d.driver_member_id"
    " LEFT JOIN crews cr ON cr.id = m.crew_id"
    " LEFT JOIN yards fy ON fy.id = d.from_yard_id"
    " LEFT JOIN yards ty ON ty.id = d.to_yard_id"
    " LEFT JOIN jobs j ON j.id = d.job_id"
)
DELIVERY_SELECT = _DELIVERY_COLUMNS + _DELIVERY_FROM
DELIVERY_LIST_SELECT = (
    _DELIVERY_COLUMNS + ", COALESCE((SELECT SUM(quantity) FROM delivery_lines"  # noqa: S608
    "   WHERE delivery_id = d.id), 0) AS total_quantity,"
    " COALESCE((SELECT SUM(dl.quantity * c2.weight_grams)"
    "   FROM delivery_lines dl JOIN components c2 ON c2.id = dl.component_id"
    "   WHERE dl.delivery_id = d.id), 0) AS total_weight_grams" + _DELIVERY_FROM
)


def delivery_lines(conn: sqlite3.Connection, delivery_id: int) -> list[Row]:
    """Delivery lines with component weights, in SKU order."""
    rows = fetch_all(
        conn,
        "SELECT dl.*, c.sku, c.name AS component_name, c.weight_grams, c.volume_litres,"
        " c.weight_grams * dl.quantity AS line_weight_grams,"
        " c.weight_grams * dl.loaded_quantity AS loaded_weight_grams,"
        " c.weight_grams * dl.delivered_quantity AS delivered_weight_grams,"
        " c.volume_litres * dl.quantity AS line_volume_litres,"
        " c.volume_litres * dl.loaded_quantity AS loaded_volume_litres"
        " FROM delivery_lines dl JOIN components c ON c.id = dl.component_id"
        " WHERE dl.delivery_id = ? ORDER BY c.sku",
        (delivery_id,),
    )
    return rows


def delivery_row(conn: sqlite3.Connection, delivery_id: int) -> Row:
    row = fetch_one(conn, DELIVERY_SELECT + " WHERE d.id = ?", (delivery_id,))
    if row is None:
        raise NotFoundError(f"delivery {delivery_id} does not exist", code="delivery_not_found")
    lines = delivery_lines(conn, delivery_id)
    row["lines"] = lines
    row["total_quantity"] = sum(int(line["quantity"]) for line in lines)
    row["total_loaded_quantity"] = sum(int(line["loaded_quantity"]) for line in lines)
    row["total_delivered_quantity"] = sum(int(line["delivered_quantity"]) for line in lines)
    row["total_weight_grams"] = sum(int(line["line_weight_grams"]) for line in lines)
    row["loaded_weight_grams"] = sum(int(line["loaded_weight_grams"]) for line in lines)
    row["total_volume_litres"] = sum(int(line["line_volume_litres"]) for line in lines)
    row["loaded_volume_litres"] = sum(int(line["loaded_volume_litres"]) for line in lines)
    row["distance_km"] = format_distance_km(int(row["distance_metres"]))
    return row


def get_delivery(db: Database, delivery_id: int) -> Row:
    with db.read() as conn:
        return delivery_row(conn, delivery_id)


def _hire_for_delivery(conn: sqlite3.Connection, kind: str, hire_id: int | None) -> Row | None:
    if kind == "transfer":
        if hire_id is not None:
            raise ValidationError(
                "a transfer moves stock between yards and takes no hire",
                code="delivery_hire_not_allowed",
            )
        return None
    if hire_id is None:
        raise ValidationError(f"a {kind} needs a hire (--hire-id)", code="delivery_hire_required")
    hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
    if hire is None:
        raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
    allowed = ("reserved", "on_hire") if kind == "delivery" else ("on_hire",)
    if hire["status"] not in allowed:
        raise StateError(
            f"hire {hire['reference']} is {hire['status']}; a {kind} needs a hire "
            f"that is {' or '.join(allowed)}",
            code="delivery_hire_state_invalid",
        )
    return hire


def _resolve_lines(
    conn: sqlite3.Connection,
    *,
    kind: str,
    hire: Row | None,
    lines: Sequence[tuple[str, int]] | None,
) -> list[tuple[int, int | None, int]]:
    """Resolve requested lines to ``(component_id, hire_line_id, quantity)``."""
    hire_lines: dict[str, Row] = {}
    if hire is not None:
        for row in fetch_all(
            conn,
            "SELECT hl.id AS hire_line_id, hl.component_id, hl.quantity,"
            " hl.quantity - hl.returned_quantity - hl.damaged_quantity"
            "   - hl.lost_quantity AS outstanding,"
            " c.sku, c.status AS component_status"
            " FROM hire_lines hl JOIN components c ON c.id = hl.component_id"
            " WHERE hl.hire_id = ? ORDER BY c.sku",
            (hire["id"],),
        ):
            hire_lines[str(row["sku"])] = row

    def cap_for(row: Row) -> int:
        if kind == "delivery" and hire is not None and hire["status"] == "reserved":
            return int(row["quantity"])
        return int(row["outstanding"])

    resolved: list[tuple[int, int | None, int]] = []
    if lines is None:
        if kind == "transfer":
            raise ValidationError(
                "a transfer needs explicit lines (--line SKU:QTY)",
                code="delivery_lines_required",
            )
        for sku, row in hire_lines.items():
            quantity = cap_for(row)
            if quantity <= 0:
                continue
            if row["component_status"] != "active":
                raise ConflictError(
                    f"component {sku} is retired and cannot be moved",
                    code="component_retired",
                )
            resolved.append((int(row["component_id"]), int(row["hire_line_id"]), quantity))
    else:
        seen: set[str] = set()
        for raw_sku, quantity in lines:
            sku = require_sku(raw_sku)
            require_positive_int(quantity, field="quantity")
            if sku in seen:
                raise ValidationError(
                    f"line for {sku} is repeated; combine the quantities",
                    code="delivery_line_duplicate",
                )
            seen.add(sku)
            if hire is not None:
                hire_line = hire_lines.get(sku)
                if hire_line is None:
                    raise ValidationError(
                        f"hire {hire['reference']} has no line for {sku}",
                        code="delivery_line_not_on_hire",
                    )
                if hire_line["component_status"] != "active":
                    raise ConflictError(
                        f"component {sku} is retired and cannot be moved",
                        code="component_retired",
                    )
                cap = cap_for(hire_line)
                if quantity > cap:
                    raise ConflictError(
                        f"a {kind} for hire {hire['reference']} can carry at most "
                        f"{cap} unit(s) of {sku}, {quantity} requested",
                        code="delivery_line_exceeds_hire",
                    )
                resolved.append(
                    (int(hire_line["component_id"]), int(hire_line["hire_line_id"]), quantity)
                )
            else:
                component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (sku,))
                if component is None:
                    raise NotFoundError(
                        f"component {sku} does not exist", code="component_not_found"
                    )
                if component["status"] != "active":
                    raise ConflictError(
                        f"component {sku} is retired and cannot be moved",
                        code="component_retired",
                    )
                resolved.append((int(component["id"]), None, quantity))
    if not resolved:
        raise ValidationError("the delivery has no lines to carry", code="delivery_no_lines")
    return resolved


def check_driver(
    conn: sqlite3.Connection,
    driver_member_id: int | None,
    *,
    vehicle_id: int | None = None,
    on_date: date | None = None,
) -> Row | None:
    """Validate a driver assignment: active driver, active crew, licence.

    With a vehicle and date, the licence gate applies too (opt-in
    by record: see :func:`standfast.fleet.check_driver_licence`).
    """
    if driver_member_id is None:
        return None
    member = fetch_one(
        conn,
        "SELECT m.*, cr.name AS crew_name, cr.status AS crew_status"
        " FROM crew_members m JOIN crews cr ON cr.id = m.crew_id WHERE m.id = ?",
        (driver_member_id,),
    )
    if member is None:
        raise NotFoundError(
            f"crew member {driver_member_id} does not exist", code="crew_member_not_found"
        )
    if not int(member["active"]):
        raise ConflictError(
            f"crew member {member['name']!r} is inactive and cannot drive",
            code="driver_inactive",
        )
    if member["role"] != "driver":
        raise ConflictError(
            f"crew member {member['name']!r} is a {member['role']}, not a driver",
            code="driver_role_invalid",
        )
    if member["crew_status"] != "active":
        raise ConflictError(
            f"crew {member['crew_name']!r} is inactive and cannot take deliveries",
            code="crew_inactive",
        )
    check_driver_licence(conn, driver_member_id, vehicle_id=vehicle_id, on_date=on_date)
    return member


def plan_delivery(
    db: Database,
    *,
    actor: str,
    kind: str,
    scheduled_date: date | None = None,
    window_start: str | None = None,
    window_end: str | None = None,
    hire_id: int | None = None,
    job_id: int | None = None,
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
    from_yard_id: int | None = None,
    to_yard_id: int | None = None,
    distance_metres: int = 0,
    waiting_minutes: int = 0,
    tariff: Tariff | None = None,
    lines: Sequence[tuple[str, int]] | None = None,
    notes: str | None = None,
) -> Row:
    """Plan one trip, pricing it and checking every assignment.

    Date and window may be inherited from a linked diary job. Lines
    default from the hire as described in the module docstring. The
    charge is computed from the tariff snapshot now; waiting time can
    be corrected when the trip completes or fails.
    """
    actor = require_actor(actor)
    clean_kind = require_choice(kind, DELIVERY_KINDS, field="delivery kind")
    if tariff is None:
        tariff = Tariff()
    charge = calculate_charge(
        distance_metres=distance_metres, waiting_minutes=waiting_minutes, tariff=tariff
    )
    with db.transaction() as conn:
        if job_id is not None:
            job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
            if job is None:
                raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
            if job["kind"] not in JOB_KINDS_FOR_DELIVERY[clean_kind]:
                raise ValidationError(
                    f"a {clean_kind} cannot attach to a {job['kind']} job ({job['reference']})",
                    code="delivery_job_kind_mismatch",
                )
            if job["status"] in ("completed", "cancelled"):
                raise StateError(
                    f"job {job['reference']} is {job['status']} and cannot take a delivery",
                    code="delivery_job_state_invalid",
                )
            if (
                hire_id is not None
                and job["hire_id"] is not None
                and hire_id != int(job["hire_id"])
            ):
                raise ValidationError(
                    f"job {job['reference']} belongs to hire {job['hire_id']}, not hire {hire_id}",
                    code="delivery_job_hire_mismatch",
                )
            if hire_id is None and job["hire_id"] is not None:
                hire_id = int(job["hire_id"])
            if scheduled_date is None:
                scheduled_date = date.fromisoformat(str(job["scheduled_date"]))
            if window_start is None:
                window_start = str(job["start_time"])
            if window_end is None:
                window_end = str(job["end_time"])
        if scheduled_date is None or window_start is None or window_end is None:
            raise ValidationError(
                "a delivery needs a scheduled date and time window (or a job to inherit them from)",
                code="delivery_window_required",
            )
        clean_start = parse_time(window_start, field="window start")
        clean_end = parse_time(window_end, field="window end")
        require_time_range(clean_start, clean_end)

        hire = _hire_for_delivery(conn, clean_kind, hire_id)
        if clean_kind == "transfer":
            if from_yard_id is None or to_yard_id is None:
                raise ValidationError(
                    "a transfer needs --from-yard-id and --to-yard-id",
                    code="delivery_yards_required",
                )
            if from_yard_id == to_yard_id:
                raise ValidationError("a transfer's yards must differ", code="delivery_yards_same")
        if clean_kind == "delivery" and to_yard_id is not None:
            raise ValidationError(
                "a delivery goes to a hire site, not a yard; use a transfer between yards",
                code="delivery_to_yard_not_allowed",
            )
        if from_yard_id is not None:
            require_active_yard(conn, from_yard_id)
        if to_yard_id is not None:
            require_active_yard(conn, to_yard_id)

        check_crew_vehicle(conn, None, vehicle_id, scheduled_date)
        check_driver(conn, driver_member_id, vehicle_id=vehicle_id, on_date=scheduled_date)
        check_delivery_conflicts(
            conn,
            scheduled_date=scheduled_date,
            window_start=clean_start,
            window_end=clean_end,
            vehicle_id=vehicle_id,
            driver_member_id=driver_member_id,
            linked_job_id=job_id,
        )
        resolved = _resolve_lines(conn, kind=clean_kind, hire=hire, lines=lines)

        cursor = conn.execute(
            "INSERT INTO deliveries (reference, kind, hire_id, job_id, vehicle_id,"
            " driver_member_id, from_yard_id, to_yard_id, scheduled_date, window_start,"
            " window_end, distance_metres, base_rate_cents, per_km_rate_cents,"
            " waiting_block_cents, waiting_minutes, distance_charge_cents,"
            " waiting_charge_cents, charge_cents, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?)",
            (
                clean_kind,
                hire_id,
                job_id,
                vehicle_id,
                driver_member_id,
                from_yard_id,
                to_yard_id,
                scheduled_date.isoformat(),
                clean_start,
                clean_end,
                distance_metres,
                tariff.base_cents,
                tariff.per_km_cents,
                tariff.waiting_block_cents,
                waiting_minutes,
                charge.distance_cents,
                charge.waiting_cents,
                charge.total_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        delivery_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "deliveries", delivery_id, "DLV")
        for component_id, hire_line_id, quantity in resolved:
            conn.execute(
                "INSERT INTO delivery_lines (delivery_id, component_id, hire_line_id,"
                " quantity) VALUES (?, ?, ?, ?)",
                (delivery_id, component_id, hire_line_id, quantity),
            )
        db.audit(
            conn,
            actor=actor,
            action="delivery.plan",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": reference,
                "kind": clean_kind,
                "hire_id": hire_id,
                "job_id": job_id,
                "vehicle_id": vehicle_id,
                "driver_member_id": driver_member_id,
                "date": scheduled_date.isoformat(),
                "charge_cents": charge.total_cents,
            },
        )
        return delivery_row(conn, delivery_id)


def list_deliveries(
    db: Database,
    *,
    status: str | None = None,
    kind: str | None = None,
    hire_id: int | None = None,
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Row]:
    """Deliveries in schedule order, filtered as asked.

    Rows carry totals (quantity, weight) but not lines; ``show`` one
    delivery for its lines.
    """
    if status is not None:
        status = require_choice(status, DELIVERY_STATUSES, field="delivery status")
    if kind is not None:
        kind = require_choice(kind, DELIVERY_KINDS, field="delivery kind")
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"to date ({date_to.isoformat()}) is before from date ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            DELIVERY_LIST_SELECT
            + " WHERE (? IS NULL OR d.status = ?) AND (? IS NULL OR d.kind = ?)"
            " AND (? IS NULL OR d.hire_id = ?) AND (? IS NULL OR d.vehicle_id = ?)"
            " AND (? IS NULL OR d.driver_member_id = ?)"
            " AND (? IS NULL OR d.scheduled_date >= ?)"
            " AND (? IS NULL OR d.scheduled_date <= ?)"
            " ORDER BY d.scheduled_date, d.window_start, d.id",
            (
                status,
                status,
                kind,
                kind,
                hire_id,
                hire_id,
                vehicle_id,
                vehicle_id,
                driver_member_id,
                driver_member_id,
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
    for row in rows:
        row["distance_km"] = format_distance_km(int(row["distance_metres"]))
    return rows

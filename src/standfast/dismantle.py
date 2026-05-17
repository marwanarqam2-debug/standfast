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

from standfast.errors import ConflictError, ValidationError
from standfast.hires import hire_row
from standfast.plan_steps import decorate_plan, fetch_step, fetch_steps
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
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


def _draft_plan(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    plan = plan_row(conn, plan_id, as_of=as_of)
    require_status(
        plan,
        ("draft",),
        f"plan {plan['reference']} is {plan['status']}, not draft",
        code="dismantle_plan_not_draft",
    )
    return plan


def add_step(
    db: Database,
    *,
    actor: str,
    plan_id: int,
    title: str,
    planned_start: date,
    planned_end: date,
    weight_bp: int,
    kind: str = "other",
    sequence: int | None = None,
    as_of: date | None = None,
) -> Row:
    """Add one strike step to a draft plan."""
    actor = require_actor(actor)
    clean_title = require_text(title, field="step title")
    clean_kind = require_choice(kind, STEP_KINDS, field="step kind")
    require_date_range(
        planned_start, planned_end, start_field="planned start", end_field="planned end"
    )
    if not 1 <= weight_bp <= 10_000:
        raise ValidationError(
            f"weight_bp must be 1-10000: {weight_bp}", code="dismantle_weight_invalid"
        )
    if sequence is not None and sequence <= 0:
        raise ValidationError(
            f"sequence must be positive: {sequence}", code="dismantle_sequence_invalid"
        )
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _draft_plan(conn, plan_id, as_of=effective)
        chosen = sequence
        if chosen is None:
            chosen = max((int(step["sequence"]) for step in plan["steps"]), default=0) + 1
        elif any(int(step["sequence"]) == chosen for step in plan["steps"]):
            raise ConflictError(
                f"plan {plan['reference']} already has a step at sequence {chosen}",
                code="dismantle_sequence_taken",
            )
        cursor = conn.execute(
            "INSERT INTO dismantle_steps (plan_id, sequence, kind, title, weight_bp,"
            " planned_start, planned_end, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                plan_id,
                chosen,
                clean_kind,
                clean_title,
                weight_bp,
                planned_start.isoformat(),
                planned_end.isoformat(),
                db.now_iso(),
            ),
        )
        step_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "dismantle.step_add",
            "dismantle_plan",
            plan_id,
            {"step_id": step_id, "sequence": chosen, "kind": clean_kind},
        )
        return step_row(conn, step_id)


def reverse_erection_steps(
    db: Database, *, actor: str, plan_id: int, as_of: date | None = None
) -> Row:
    """Seed strike steps by reversing the linked erection sequence.

    The last thing built is the first thing struck: erection steps
    in reverse order, same weights (so they still sum exactly),
    titles prefixed "Strike:". Draft plans with no steps only --
    reversing over hand-written steps would double the sequence.
    """
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _draft_plan(conn, plan_id, as_of=effective)
        if plan["erection_plan_id"] is None:
            raise ConflictError(
                f"plan {plan['reference']} has no linked erection plan to reverse",
                code="dismantle_no_erection_plan",
            )
        if plan["steps"]:
            raise ConflictError(
                f"plan {plan['reference']} already has steps; reverse seeds an empty plan",
                code="dismantle_steps_exist",
            )
        erection_steps = fetch_steps(conn, "erection_steps", int(plan["erection_plan_id"]))
        if not erection_steps:
            raise ConflictError(
                "linked erection plan has no steps to reverse",
                code="dismantle_erection_no_steps",
            )
        for sequence, step in enumerate(reversed(erection_steps), start=1):
            conn.execute(
                "INSERT INTO dismantle_steps (plan_id, sequence, kind, title, weight_bp,"
                " planned_start, planned_end, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    plan_id,
                    sequence,
                    _REVERSE_KIND.get(str(step["kind"]), "other"),
                    f"Strike: {step['title']}",
                    step["weight_bp"],
                    plan["planned_start"],
                    plan["planned_end"],
                    db.now_iso(),
                ),
            )
        db.audit(
            conn,
            actor,
            "dismantle.reverse_erection",
            "dismantle_plan",
            plan_id,
            {"erection_plan_id": plan["erection_plan_id"], "steps": len(erection_steps)},
        )
        return plan_row(conn, plan_id, as_of=effective)


def set_forecast(
    db: Database,
    *,
    actor: str,
    plan_id: int,
    sku: str,
    forecast_quantity: int,
    as_of: date | None = None,
) -> Row:
    """Adjust one recovery forecast before recording starts."""
    actor = require_actor(actor)
    if forecast_quantity < 0:
        raise ValidationError("forecast must not be negative", code="int_negative")
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _draft_plan(conn, plan_id, as_of=effective)
        line = fetch_one(
            conn,
            "SELECT r.* FROM dismantle_recovery_lines r"
            " JOIN components c ON c.id = r.component_id"
            " WHERE r.plan_id = ? AND c.sku = ?",
            (plan_id, sku),
        )
        if line is None:
            raise ValidationError(
                f"plan {plan['reference']} has no recovery line for {sku}",
                code="dismantle_recovery_line_not_found",
            )
        if forecast_quantity > int(line["issued_quantity"]):
            raise ValidationError(
                f"forecast {forecast_quantity} exceeds issued {line['issued_quantity']} for {sku}",
                code="dismantle_forecast_exceeds_issued",
            )
        conn.execute(
            "UPDATE dismantle_recovery_lines SET forecast_quantity = ? WHERE id = ?",
            (forecast_quantity, line["id"]),
        )
        db.audit(
            conn,
            actor,
            "dismantle.forecast",
            "dismantle_plan",
            plan_id,
            {"sku": sku, "forecast_quantity": forecast_quantity},
        )
        return plan_row(conn, plan_id, as_of=effective)

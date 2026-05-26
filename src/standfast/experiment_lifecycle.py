"""Pricing experiment lifecycle: start, observe, conclude, apply.

Split from :mod:`standfast.experiments` at the lifecycle seam so
neither module grows past the size cap. The honesty rules live
there: assignment reprices nobody, outcomes sit on the assigned
arm, conclusion is segregated, apply is explicit and once-only.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, ValidationError
from standfast.experiments import EXPERIMENT_DECISIONS, arm_for, experiment_row
from standfast.pricing import _price_list_row
from standfast.pricing_resolve import resolve_rate
from standfast.store import Database, Row, fetch_one, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_segregated,
    require_sku,
    require_status,
    require_text,
)


def start_experiment(
    db: Database, *, actor: str, experiment_id: int, started_on: date | None = None
) -> Row:
    """Start observing: both lists must be active, someone assigned."""
    actor = require_actor(actor)
    effective = started_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        require_status(
            experiment,
            ("draft",),
            f"experiment {experiment['reference']} is {experiment['status']}, not draft",
            code="experiment_not_draft",
        )
        for label, list_id in (
            ("control", experiment["control_price_list_id"]),
            ("variant", experiment["variant_price_list_id"]),
        ):
            price_list = _price_list_row(conn, int(list_id))
            if price_list["status"] != "active":
                raise ConflictError(
                    f"{label} price list {price_list['name']!r} is"
                    f" {price_list['status']}, not active",
                    code="experiment_list_not_active",
                )
        if not int(experiment["assigned_customers"]):
            raise ConflictError(
                f"experiment {experiment['reference']} has no assigned customers",
                code="experiment_no_assignments",
            )
        conn.execute(
            "UPDATE pricing_experiments SET status = 'running', started_by = ?,"
            " started_on = ? WHERE id = ?",
            (actor, effective.isoformat(), experiment_id),
        )
        db.audit(
            conn,
            actor,
            "experiment.start",
            "pricing_experiment",
            experiment_id,
            {"assigned_customers": experiment["assigned_customers"]},
        )
        return experiment_row(conn, experiment_id)


def cancel_experiment(
    db: Database,
    *,
    actor: str,
    experiment_id: int,
    reason: str,
    cancelled_on: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    effective = cancelled_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        require_status(
            experiment,
            ("draft", "running"),
            f"experiment {experiment['reference']} is {experiment['status']}"
            " and cannot be cancelled",
            code="experiment_not_cancellable",
        )
        conn.execute(
            "UPDATE pricing_experiments SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_on = ?, cancel_reason = ? WHERE id = ?",
            (actor, effective.isoformat(), clean_reason, experiment_id),
        )
        db.audit(
            conn,
            actor,
            "experiment.cancel",
            "pricing_experiment",
            experiment_id,
            {"reason": clean_reason},
        )
        return experiment_row(conn, experiment_id)


def preview_experiment_rate(
    db: Database,
    experiment_id: int,
    customer_id: int,
    *,
    sku: str,
    on_date: date,
    weeks: int,
) -> Row:
    """What each arm would charge this customer; a preview only.

    Resolution itself never consults experiments, so this states
    both arms' rates without changing what a real line resolves.
    """
    require_positive_int(weeks, field="weeks")
    clean_sku = require_sku(sku)
    with db.read() as conn:
        experiment = experiment_row(conn, experiment_id)
        customer = require_row(
            conn,
            "SELECT id, name FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise ValidationError(
                f"component {clean_sku} does not exist", code="component_not_found"
            )
        assignment = fetch_one(
            conn,
            "SELECT arm FROM pricing_experiment_assignments"
            " WHERE experiment_id = ? AND customer_id = ?",
            (experiment_id, customer_id),
        )
        arms = {}
        for arm, list_id in (
            ("control", experiment["control_price_list_id"]),
            ("variant", experiment["variant_price_list_id"]),
        ):
            arms[arm] = resolve_rate(
                conn,
                customer_id=customer_id,
                component=component,
                on_date=on_date,
                weeks=weeks,
                price_list_id_override=int(list_id),
            )
    bucket, hashed_arm = arm_for(experiment, customer_id)
    return {
        "experiment_id": experiment_id,
        "experiment_reference": experiment["reference"],
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "sku": clean_sku,
        "on_date": on_date.isoformat(),
        "weeks": weeks,
        "bucket_bp": bucket,
        "hashed_arm": hashed_arm,
        "assigned_arm": assignment["arm"] if assignment else None,
        "control": arms["control"],
        "variant": arms["variant"],
        "preview_only": True,
    }


def record_outcome(
    db: Database,
    *,
    actor: str,
    experiment_id: int,
    customer_id: int,
    revenue_cents: int,
    recorded_on: date | None = None,
    hire_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Record one outcome against the customer's assigned arm.

    The arm is read from the assignment, never supplied, so an
    outcome cannot be credited to the wrong arm. Outcomes record
    only while running, inside the stated window.
    """
    actor = require_actor(actor)
    if revenue_cents < 0:
        raise ValidationError("revenue must not be negative", code="int_negative")
    effective = recorded_on or date.today()
    clean_notes = optional_text(notes, field="notes")
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        require_status(
            experiment,
            ("running",),
            f"experiment {experiment['reference']} is {experiment['status']}, not running",
            code="experiment_not_running",
        )
        if not str(experiment["starts_on"]) <= effective.isoformat() <= str(experiment["ends_on"]):
            raise ValidationError(
                f"outcome date {effective} is outside the experiment window"
                f" {experiment['starts_on']} to {experiment['ends_on']}",
                code="experiment_outcome_outside_window",
            )
        assignment = fetch_one(
            conn,
            "SELECT * FROM pricing_experiment_assignments"
            " WHERE experiment_id = ? AND customer_id = ?",
            (experiment_id, customer_id),
        )
        if assignment is None:
            raise ConflictError(
                f"customer {customer_id} is not assigned to experiment {experiment['reference']}",
                code="experiment_customer_unassigned",
            )
        if hire_id is not None:
            hire = require_row(
                conn,
                "SELECT id, customer_id FROM hires WHERE id = ?",
                (hire_id,),
                f"hire {hire_id} does not exist",
                code="hire_not_found",
            )
            if int(hire["customer_id"]) != customer_id:
                raise ConflictError(
                    "hire belongs to a different customer than the outcome",
                    code="experiment_outcome_hire_mismatch",
                )
        cursor = conn.execute(
            "INSERT INTO pricing_experiment_outcomes (experiment_id, customer_id, arm,"
            " hire_id, revenue_cents, recorded_by, recorded_on, notes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                experiment_id,
                customer_id,
                assignment["arm"],
                hire_id,
                revenue_cents,
                actor,
                effective.isoformat(),
                clean_notes,
                db.now_iso(),
            ),
        )
        outcome_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "experiment.outcome",
            "pricing_experiment",
            experiment_id,
            {"customer_id": customer_id, "arm": assignment["arm"], "revenue_cents": revenue_cents},
        )
        return require_row(
            conn,
            "SELECT o.*, cu.name AS customer_name FROM pricing_experiment_outcomes o"
            " JOIN customers cu ON cu.id = o.customer_id WHERE o.id = ?",
            (outcome_id,),
            "outcome vanished",
            code="experiment_outcome_not_found",
        )


def conclude_experiment(
    db: Database,
    *,
    actor: str,
    experiment_id: int,
    decision: str,
    conclusion: str,
    concluded_on: date | None = None,
) -> Row:
    """Conclude with a decision, segregated from the creator."""
    actor = require_actor(actor)
    clean_decision = require_choice(decision, EXPERIMENT_DECISIONS, field="decision")
    clean_conclusion = require_text(conclusion, field="conclusion", max_length=1000)
    effective = concluded_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        require_status(
            experiment,
            ("running",),
            f"experiment {experiment['reference']} is {experiment['status']}, not running",
            code="experiment_not_running",
        )
        require_segregated(
            actor,
            str(experiment["created_by"]),
            "experiment conclusion must come from someone other than"
            f" its creator ({experiment['created_by']})",
            code="experiment_conclusion_segregation",
        )
        conn.execute(
            "UPDATE pricing_experiments SET status = 'concluded', concluded_by = ?,"
            " concluded_on = ?, decision = ?, conclusion = ? WHERE id = ?",
            (actor, effective.isoformat(), clean_decision, clean_conclusion, experiment_id),
        )
        db.audit(
            conn,
            actor,
            "experiment.conclude",
            "pricing_experiment",
            experiment_id,
            {"decision": clean_decision},
        )
        return experiment_row(conn, experiment_id)


def apply_experiment(
    db: Database, *, actor: str, experiment_id: int, applied_on: date | None = None
) -> Row:
    """Explicitly move variant-arm customers onto the variant list.

    The only moment an experiment reprices anyone: after a
    segregated adopt conclusion, by a named actor, exactly once,
    with the moved count stored and audited. Control customers
    keep whatever list they already had.
    """
    actor = require_actor(actor)
    effective = applied_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        require_status(
            experiment,
            ("concluded",),
            f"experiment {experiment['reference']} is {experiment['status']}, not concluded",
            code="experiment_not_concluded",
        )
        if experiment["decision"] != "adopt":
            raise ConflictError(
                f"experiment {experiment['reference']} decision is"
                f" {experiment['decision']}, not adopt; nothing to apply",
                code="experiment_not_adopted",
            )
        variant_list = _price_list_row(conn, int(experiment["variant_price_list_id"]))
        if variant_list["status"] != "active":
            raise ConflictError(
                f"variant price list {variant_list['name']!r} is"
                f" {variant_list['status']}, not active",
                code="experiment_list_not_active",
            )
        cursor = conn.execute(
            "UPDATE customers SET price_list_id = ? WHERE id IN"
            " (SELECT customer_id FROM pricing_experiment_assignments"
            "   WHERE experiment_id = ? AND arm = 'variant')",
            (experiment["variant_price_list_id"], experiment_id),
        )
        moved = int(cursor.rowcount)
        conn.execute(
            "UPDATE pricing_experiments SET status = 'applied', applied_by = ?,"
            " applied_on = ?, applied_customer_count = ? WHERE id = ?",
            (actor, effective.isoformat(), moved, experiment_id),
        )
        db.audit(
            conn,
            actor,
            "experiment.apply",
            "pricing_experiment",
            experiment_id,
            {
                "moved_customers": moved,
                "variant_price_list_id": experiment["variant_price_list_id"],
            },
        )
        return experiment_row(conn, experiment_id)

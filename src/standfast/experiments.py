"""Pricing experiments: assign, observe, conclude, apply explicitly.

An experiment compares a control price list with a variant list
over a stated window. The honesty rules:

* Assignment is a stated deterministic hash --
  ``sha256("{salt}:{experiment_id}:{customer_id}")``, first eight
  bytes modulo 10000 basis points; below ``allocation_bp`` is the
  variant arm. Anyone can recompute a customer's arm; nobody can
  quietly move a customer between arms, because assignment rows
  are unique per customer and the bucket is stored beside them.
* Assignment changes nothing. It does not touch the customer's
  price list and rate resolution never consults experiments, so
  no customer is repriced by being observed. A preview resolves
  what each arm *would* charge, stated as a preview.
* Outcomes are recorded against the assigned arm (a mismatched
  arm refuses), so conversion and revenue per arm are exact
  counts and cents, with ``null`` rates over empty arms.
* Conclusion is segregated from creation. Applying an adopted
  experiment is a separate explicit act that moves variant-arm
  customers onto the variant list exactly once and counts them.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import basis_points
from standfast.pricing import _price_list_row
from standfast.pricing_resolve import resolve_rate
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_positive_int,
    require_segregated,
    require_sku,
    require_status,
    require_text,
)

EXPERIMENT_STATUSES = ("draft", "running", "concluded", "applied", "cancelled")
EXPERIMENT_ARMS = ("control", "variant")
EXPERIMENT_DECISIONS = ("adopt", "reject", "inconclusive")


def experiment_row(conn: sqlite3.Connection, experiment_id: int) -> Row:
    return require_row(
        conn,
        "SELECT e.*, c.name AS control_price_list_name,"
        " v.name AS variant_price_list_name,"
        " (SELECT COUNT(*) FROM pricing_experiment_assignments a"
        "   WHERE a.experiment_id = e.id) AS assigned_customers,"
        " (SELECT COUNT(*) FROM pricing_experiment_assignments a"
        "   WHERE a.experiment_id = e.id AND a.arm = 'variant')"
        "   AS variant_customers,"
        " (SELECT COUNT(*) FROM pricing_experiment_outcomes o"
        "   WHERE o.experiment_id = e.id) AS outcome_count"
        " FROM pricing_experiments e"
        " JOIN price_lists c ON c.id = e.control_price_list_id"
        " JOIN price_lists v ON v.id = e.variant_price_list_id"
        " WHERE e.id = ?",
        (experiment_id,),
        f"pricing experiment {experiment_id} does not exist",
        code="experiment_not_found",
    )


def create_experiment(
    db: Database,
    *,
    actor: str,
    name: str,
    hypothesis: str,
    control_price_list_id: int,
    variant_price_list_id: int,
    allocation_bp: int,
    starts_on: date,
    ends_on: date,
    salt: str | None = None,
    notes: str | None = None,
) -> Row:
    """Draft one experiment over two existing, distinct price lists."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="experiment name")
    clean_hypothesis = require_text(hypothesis, field="hypothesis", max_length=1000)
    clean_salt = require_text(salt or clean_name, field="salt", max_length=200)
    clean_notes = optional_text(notes, field="notes")
    if not 1 <= allocation_bp <= 9999:
        raise ValidationError(
            f"allocation must be 1-9999 basis points: {allocation_bp}",
            code="experiment_allocation_invalid",
        )
    if control_price_list_id == variant_price_list_id:
        raise ValidationError(
            "control and variant price lists must differ",
            code="experiment_lists_identical",
        )
    require_date_range(starts_on, ends_on, start_field="starts on", end_field="ends on")
    with db.transaction() as conn:
        _price_list_row(conn, control_price_list_id)
        _price_list_row(conn, variant_price_list_id)
        if fetch_one(conn, "SELECT id FROM pricing_experiments WHERE name = ?", (clean_name,)):
            raise ConflictError(
                f"pricing experiment {clean_name!r} already exists",
                code="experiment_exists",
            )
        cursor = conn.execute(
            "INSERT INTO pricing_experiments (reference, name, hypothesis,"
            " control_price_list_id, variant_price_list_id, allocation_bp, salt,"
            " starts_on, ends_on, created_by, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                clean_hypothesis,
                control_price_list_id,
                variant_price_list_id,
                allocation_bp,
                clean_salt,
                starts_on.isoformat(),
                ends_on.isoformat(),
                actor,
                clean_notes,
                db.now_iso(),
            ),
        )
        experiment_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "pricing_experiments", experiment_id, "EXP")
        db.audit(
            conn,
            actor,
            "experiment.create",
            "pricing_experiment",
            experiment_id,
            {"reference": reference, "allocation_bp": allocation_bp},
        )
        return experiment_row(conn, experiment_id)


def list_experiments(db: Database, *, status: str | None = None) -> list[Row]:
    clean_status = choice_or_none(status, EXPERIMENT_STATUSES, field="experiment status")
    return filtered_rows(
        db,
        "SELECT e.*, c.name AS control_price_list_name,"
        " v.name AS variant_price_list_name,"
        " (SELECT COUNT(*) FROM pricing_experiment_assignments a"
        "   WHERE a.experiment_id = e.id) AS assigned_customers"
        " FROM pricing_experiments e"
        " JOIN price_lists c ON c.id = e.control_price_list_id"
        " JOIN price_lists v ON v.id = e.variant_price_list_id",
        filters={"e.status = ?": clean_status},
        suffix=" ORDER BY e.starts_on, e.id",
    )


def get_experiment(db: Database, experiment_id: int) -> Row:
    with db.read() as conn:
        row = experiment_row(conn, experiment_id)
        row["assignments"] = fetch_all(
            conn,
            "SELECT a.*, cu.name AS customer_name"
            " FROM pricing_experiment_assignments a"
            " JOIN customers cu ON cu.id = a.customer_id"
            " WHERE a.experiment_id = ? ORDER BY a.arm, cu.name, a.customer_id",
            (experiment_id,),
        )
        row["outcomes"] = fetch_all(
            conn,
            "SELECT o.*, cu.name AS customer_name"
            " FROM pricing_experiment_outcomes o"
            " JOIN customers cu ON cu.id = o.customer_id"
            " WHERE o.experiment_id = ? ORDER BY o.recorded_on, o.id",
            (experiment_id,),
        )
        row["arms"] = _arm_metrics(conn, experiment_id)
        return row


def _arm_metrics(conn: sqlite3.Connection, experiment_id: int) -> list[Row]:
    """Exact per-arm counts and cents; rates null over empty arms."""
    rows = fetch_all(
        conn,
        "SELECT a.arm,"
        " COUNT(DISTINCT a.customer_id) AS assigned_customers,"
        " COUNT(DISTINCT o.customer_id) AS customers_with_outcome,"
        " COUNT(o.id) AS outcome_count,"
        " COALESCE(SUM(o.revenue_cents), 0) AS revenue_cents"
        " FROM pricing_experiment_assignments a"
        " LEFT JOIN pricing_experiment_outcomes o"
        "   ON o.experiment_id = a.experiment_id AND o.customer_id = a.customer_id"
        " WHERE a.experiment_id = ? GROUP BY a.arm",
        (experiment_id,),
    )
    by_arm = {str(row["arm"]): row for row in rows}
    metrics: list[Row] = []
    for arm in EXPERIMENT_ARMS:
        row = by_arm.get(
            arm,
            {
                "arm": arm,
                "assigned_customers": 0,
                "customers_with_outcome": 0,
                "outcome_count": 0,
                "revenue_cents": 0,
            },
        )
        assigned = int(row["assigned_customers"])
        converted = int(row["customers_with_outcome"])
        revenue = int(row["revenue_cents"])
        row["conversion_bp"] = basis_points(converted, assigned)
        # Mean revenue per assigned customer, half-up to whole
        # cents; the exact total and denominator sit beside it.
        row["revenue_per_assigned_cents"] = (
            (2 * revenue + assigned) // (2 * assigned) if assigned else None
        )
        metrics.append(row)
    control, variant = metrics
    control_bp = control["conversion_bp"]
    variant_bp = variant["conversion_bp"]
    lift = (
        basis_points(int(variant_bp) - int(control_bp), int(control_bp))
        if control_bp and variant_bp is not None
        else None
    )
    for row in metrics:
        row["conversion_lift_bp"] = lift if row["arm"] == "variant" else None
    return metrics


def bucket_bp(salt: str, experiment_id: int, customer_id: int) -> int:
    """The stated assignment hash: sha256 of salt:experiment:customer."""
    digest = hashlib.sha256(f"{salt}:{experiment_id}:{customer_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 10_000


def _arm_for(experiment: Row, customer_id: int) -> tuple[int, str]:
    bucket = bucket_bp(str(experiment["salt"]), int(experiment["id"]), customer_id)
    return bucket, "variant" if bucket < int(experiment["allocation_bp"]) else "control"


def preview_assignment(db: Database, experiment_id: int, customer_id: int) -> Row:
    """What arm a customer would land in; writes nothing."""
    with db.read() as conn:
        experiment = experiment_row(conn, experiment_id)
        customer = require_row(
            conn,
            "SELECT id, name, status, price_list_id FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        existing = fetch_one(
            conn,
            "SELECT * FROM pricing_experiment_assignments"
            " WHERE experiment_id = ? AND customer_id = ?",
            (experiment_id, customer_id),
        )
    bucket, arm = _arm_for(experiment, customer_id)
    return {
        "experiment_id": experiment_id,
        "experiment_reference": experiment["reference"],
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "bucket_bp": bucket,
        "allocation_bp": experiment["allocation_bp"],
        "arm": arm,
        "already_assigned": existing is not None,
        "assigned_arm": existing["arm"] if existing else None,
        "hash": "sha256(salt:experiment_id:customer_id) first 8 bytes mod 10000",
    }


def _assign_in_tx(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    experiment: Row,
    customer_id: int,
    assigned_on: date,
) -> Row | None:
    """Insert one assignment; ``None`` when already assigned."""
    existing = fetch_one(
        conn,
        "SELECT * FROM pricing_experiment_assignments WHERE experiment_id = ? AND customer_id = ?",
        (experiment["id"], customer_id),
    )
    if existing is not None:
        return None
    bucket, arm = _arm_for(experiment, customer_id)
    cursor = conn.execute(
        "INSERT INTO pricing_experiment_assignments (experiment_id, customer_id,"
        " arm, bucket_bp, assigned_by, assigned_on, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (experiment["id"], customer_id, arm, bucket, actor, assigned_on.isoformat(), db.now_iso()),
    )
    return require_row(
        conn,
        "SELECT a.*, cu.name AS customer_name FROM pricing_experiment_assignments a"
        " JOIN customers cu ON cu.id = a.customer_id WHERE a.id = ?",
        (int(cursor.lastrowid or 0),),
        "assignment vanished",
        code="experiment_assignment_not_found",
    )


def assign_customer(
    db: Database,
    *,
    actor: str,
    experiment_id: int,
    customer_id: int,
    assigned_on: date | None = None,
) -> Row:
    """Assign one customer to their hashed arm (draft or running)."""
    actor = require_actor(actor)
    effective = assigned_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        if experiment["status"] not in ("draft", "running"):
            raise StateError(
                f"experiment {experiment['reference']} is {experiment['status']};"
                " assignments are closed",
                code="experiment_assignments_closed",
            )
        customer = require_row(
            conn,
            "SELECT id, name, status FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        if customer["status"] == "closed":
            raise ConflictError(
                f"customer {customer['name']} is closed and cannot be assigned",
                code="experiment_customer_closed",
            )
        row = _assign_in_tx(
            conn,
            db,
            actor=actor,
            experiment=experiment,
            customer_id=customer_id,
            assigned_on=effective,
        )
        if row is None:
            raise ConflictError(
                f"customer {customer_id} is already assigned to"
                f" experiment {experiment['reference']}",
                code="experiment_customer_assigned",
            )
        db.audit(
            conn,
            actor,
            "experiment.assign",
            "pricing_experiment",
            experiment_id,
            {"customer_id": customer_id, "arm": row["arm"], "bucket_bp": row["bucket_bp"]},
        )
        return row


def assign_all_customers(
    db: Database,
    *,
    actor: str,
    experiment_id: int,
    assigned_on: date | None = None,
) -> Row:
    """Assign every non-closed customer not yet assigned, in one go."""
    actor = require_actor(actor)
    effective = assigned_on or date.today()
    with db.transaction() as conn:
        experiment = experiment_row(conn, experiment_id)
        if experiment["status"] not in ("draft", "running"):
            raise StateError(
                f"experiment {experiment['reference']} is {experiment['status']};"
                " assignments are closed",
                code="experiment_assignments_closed",
            )
        customers = fetch_all(
            conn,
            "SELECT id FROM customers WHERE status != 'closed' ORDER BY id",
        )
        assigned = {"control": 0, "variant": 0}
        skipped = 0
        for customer in customers:
            row = _assign_in_tx(
                conn,
                db,
                actor=actor,
                experiment=experiment,
                customer_id=int(customer["id"]),
                assigned_on=effective,
            )
            if row is None:
                skipped += 1
            else:
                assigned[str(row["arm"])] += 1
        db.audit(
            conn,
            actor,
            "experiment.assign_all",
            "pricing_experiment",
            experiment_id,
            {**assigned, "already_assigned": skipped},
        )
        return {
            "experiment_id": experiment_id,
            "experiment_reference": experiment["reference"],
            "assigned_control": assigned["control"],
            "assigned_variant": assigned["variant"],
            "already_assigned": skipped,
        }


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
    bucket, hashed_arm = _arm_for(experiment, customer_id)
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

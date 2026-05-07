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

from standfast.errors import ConflictError, ValidationError
from standfast.money import basis_points
from standfast.pricing import _price_list_row
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_date_range,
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

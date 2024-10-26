"""Stock optimisation: how much fleet a service level requires.

For each active component the run reads the same weekly units-out
history the forecasting reports use and computes, exactly:

* mean weekly demand and its population variance (``Fraction``,
  stored as text so the frozen line reproduces bit for bit);
* safety stock ``ceil(z * sigma * sqrt(lead_weeks))`` where
  ``sigma`` is the weekly demand standard deviation and ``z`` is
  the standard-normal quantile for the service level, linearly
  interpolated between the documented table below;
* cycle stock ``ceil(mean * (lead_weeks + review_weeks))`` -- the
  demand expected while a replenishment is in flight plus one
  review period;
* recommended fleet = cycle + safety; reorder quantity is the
  shortfall against position (available + on order), rounded up
  to the supplier minimum order quantity when one is known;
* capital = reorder quantity at the cheapest supplier price, or
  replacement cost when no supplier prices the component -- the
  line says which, never silently mixing the two.

Applying a run creates one draft purchase order per supplier for
the lines that supplier can fill. Lines with no supplier are
reported, not dropped, and nothing is ever sent: sending stays a
human decision in purchasing.
"""

from __future__ import annotations

import itertools
import math
import sqlite3
from datetime import date
from fractions import Fraction

from standfast.errors import ConflictError, ValidationError
from standfast.forecasting import _history_weeks, demand_by_component
from standfast.purchasing import add_purchase_order_line, create_purchase_order
from standfast.references import assign_reference
from standfast.stock_position import stock_positions
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_positive_int,
    require_status,
)

RUN_STATUSES = ("draft", "applied", "archived")

# Standard-normal quantiles: service level (bp) -> z. Interpolation
# between rows is linear and exact; outside the table the run is
# refused rather than extrapolated.
_Z_TABLE: tuple[tuple[int, Fraction], ...] = (
    (5000, Fraction(0)),
    (8000, Fraction(842, 1000)),
    (9000, Fraction(1282, 1000)),
    (9500, Fraction(1645, 1000)),
    (9750, Fraction(1960, 1000)),
    (9900, Fraction(2326, 1000)),
    (9950, Fraction(2576, 1000)),
    (9990, Fraction(3090, 1000)),
    (9999, Fraction(3719, 1000)),
)


def service_z(service_level_bp: int) -> Fraction:
    """Exact interpolated z for a service level in basis points."""
    if not 5000 <= service_level_bp <= 9999:
        raise ValidationError(
            f"service level must be 5000 to 9999 basis points: {service_level_bp}",
            code="optimisation_service_level_invalid",
        )
    for (low_bp, low_z), (high_bp, high_z) in itertools.pairwise(_Z_TABLE):
        if low_bp <= service_level_bp <= high_bp:
            if high_bp == low_bp:
                return low_z
            share = Fraction(service_level_bp - low_bp, high_bp - low_bp)
            return low_z + share * (high_z - low_z)
    raise AssertionError("z table does not cover the validated range")


def demand_stats(series: list[int]) -> tuple[Fraction, Fraction]:
    """Exact mean and population variance of a weekly demand series."""
    if not series:
        raise ValidationError("demand series must not be empty", code="optimisation_no_history")
    mean = Fraction(sum(series), len(series))
    variance = sum(((Fraction(units) - mean) ** 2 for units in series), Fraction(0)) / len(series)
    return mean, variance


def safety_stock(mean: Fraction, variance: Fraction, *, lead_days: int, z: Fraction) -> int:
    """``ceil(z * sigma * sqrt(lead_weeks))``; zero lead, zero cover."""
    del mean  # safety stock covers variability, not the mean
    if lead_days == 0 or variance == 0 or z == 0:
        return 0
    sigma = math.sqrt(float(variance))
    return math.ceil(float(z) * sigma * math.sqrt(lead_days / 7))


def cycle_stock(mean: Fraction, *, lead_days: int, review_days: int) -> int:
    """Demand expected over lead time plus one review period, ceiled."""
    weeks = Fraction(lead_days + review_days, 7)
    exact = mean * weeks
    return -(-exact.numerator // exact.denominator)


def _run_row(conn: sqlite3.Connection, run_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM optimisation_runs WHERE id = ?",
        (run_id,),
        f"optimisation run {run_id} does not exist",
        code="optimisation_run_not_found",
    )


def run_optimisation(
    db: Database,
    *,
    actor: str,
    as_of: date,
    service_level_bp: int = 9500,
    review_days: int = 7,
    history_weeks: int = 26,
    default_lead_days: int = 14,
    notes: str | None = None,
) -> Row:
    """Compute and store one optimisation run over the whole fleet."""
    actor = require_actor(actor)
    z = service_z(service_level_bp)
    require_positive_int(review_days, field="review days")
    if review_days > 90:
        raise ValidationError("review period is at most 90 days", code="optimisation_review_wide")
    require_non_negative_int(default_lead_days, field="default lead days")
    if default_lead_days > 365:
        raise ValidationError(
            "default lead time is at most 365 days", code="optimisation_lead_wide"
        )
    starts = _history_weeks(as_of, history_weeks)
    with db.transaction() as conn:
        demand = demand_by_component(conn, starts)
        cursor = conn.execute(
            "INSERT INTO optimisation_runs (reference, as_of, service_level_bp,"
            " review_days, history_weeks, default_lead_days, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                as_of.isoformat(),
                service_level_bp,
                review_days,
                history_weeks,
                default_lead_days,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        run_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "optimisation_runs", run_id, "OPT")
        total_capital = 0
        for position in stock_positions(conn):
            component_id = int(position["component_id"])
            series = demand.get(component_id, [0] * history_weeks)
            mean, variance = demand_stats(series)
            supplier_id = position["supplier_id"]
            if supplier_id is not None:
                lead_days = int(position["lead_days"])
                lead_source = "supplier"
                unit_cost = int(position["unit_price_cents"])
                cost_source = "supplier"
                moq = int(position["minimum_order_quantity"] or 1)
            else:
                lead_days = default_lead_days
                lead_source = "run_default"
                unit_cost = int(position["replacement_cost_cents"])
                cost_source = "replacement"
                moq = 1
            safety = safety_stock(mean, variance, lead_days=lead_days, z=z)
            cycle = cycle_stock(mean, lead_days=lead_days, review_days=review_days)
            recommended = cycle + safety
            shortfall = recommended - int(position["position"])
            reorder = 0
            if shortfall > 0:
                reorder = -(-shortfall // moq) * moq
            capital = reorder * unit_cost
            total_capital += capital
            conn.execute(
                "INSERT INTO optimisation_lines (run_id, component_id, supplier_id,"
                " lead_days, lead_source, mean_weekly_demand, demand_variance,"
                " safety_stock, cycle_stock, recommended_fleet, serviceable_on_hand,"
                " committed_demand, available, on_order, position, reorder_quantity,"
                " unit_cost_cents, cost_source, capital_cents)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    component_id,
                    supplier_id,
                    lead_days,
                    lead_source,
                    str(mean),
                    str(variance),
                    safety,
                    cycle,
                    recommended,
                    position["serviceable_on_hand"],
                    position["committed_demand"],
                    position["available"],
                    position["on_order"],
                    position["position"],
                    reorder,
                    unit_cost,
                    cost_source,
                    capital,
                ),
            )
        conn.execute(
            "UPDATE optimisation_runs SET total_capital_cents = ? WHERE id = ?",
            (total_capital, run_id),
        )
        db.audit(
            conn,
            actor,
            "optimisation.run",
            "optimisation_run",
            run_id,
            {"service_level_bp": service_level_bp, "total_capital_cents": total_capital},
        )
        return get_run(db, run_id)


def list_runs(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, RUN_STATUSES, field="optimisation run status")
    return filtered_rows(
        db,
        "SELECT r.*, (SELECT COUNT(*) FROM optimisation_lines l"
        " WHERE l.run_id = r.id AND l.reorder_quantity > 0) AS reorder_lines"
        " FROM optimisation_runs r",
        filters={"r.status = ?": status},
        suffix=" ORDER BY r.id DESC",
    )


def get_run(db: Database, run_id: int) -> Row:
    with db.read() as conn:
        run = _run_row(conn, run_id)
        run["lines"] = fetch_all(
            conn,
            "SELECT l.*, c.sku, c.name AS component_name, s.name AS supplier_name"
            " FROM optimisation_lines l"
            " JOIN components c ON c.id = l.component_id"
            " LEFT JOIN suppliers s ON s.id = l.supplier_id"
            " WHERE l.run_id = ? ORDER BY l.capital_cents DESC, c.sku",
            (run_id,),
        )
        run["assumptions"] = [
            "Safety stock is ceil(z * sigma * sqrt(lead_weeks)) with z from the"
            " documented service-level table, linearly interpolated.",
            "Cycle stock is mean weekly demand over lead time plus one review"
            " period, ceiled; recommended fleet is cycle plus safety.",
            "Capital uses the cheapest supplier price where one exists and"
            " replacement cost otherwise; each line states its source.",
            "A recommendation is not an order: applying creates draft purchase"
            " orders only, and sending stays a human decision.",
        ]
    return run


def archive_run(db: Database, *, actor: str, run_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        run = _run_row(conn, run_id)
        require_status(
            run,
            ("draft",),
            f"optimisation run {run['reference']} is {run['status']} and cannot be archived",
            code="optimisation_run_not_archivable",
        )
        conn.execute("UPDATE optimisation_runs SET status = 'archived' WHERE id = ?", (run_id,))
        db.audit(conn, actor, "optimisation.archive", "optimisation_run", run_id)
        return _run_row(conn, run_id)


def apply_run(db: Database, *, actor: str, run_id: int) -> Row:
    """Create one draft purchase order per supplier; report the rest.

    Lines no supplier prices cannot become orders; they are named
    in the result instead of being silently skipped, and the run
    still counts as applied exactly once.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        run = _run_row(conn, run_id)
        require_status(
            run,
            ("draft",),
            f"optimisation run {run['reference']} is {run['status']}; only a draft"
            " run can be applied",
            code="optimisation_run_not_applicable",
        )
        lines = fetch_all(
            conn,
            "SELECT l.*, c.sku FROM optimisation_lines l"
            " JOIN components c ON c.id = l.component_id"
            " WHERE l.run_id = ? AND l.reorder_quantity > 0 ORDER BY c.sku",
            (run_id,),
        )
        by_supplier: dict[int, list[Row]] = {}
        unplaced: list[Row] = []
        for line in lines:
            if line["supplier_id"] is None:
                unplaced.append({"sku": line["sku"], "reorder_quantity": line["reorder_quantity"]})
            else:
                by_supplier.setdefault(int(line["supplier_id"]), []).append(line)
        orders: list[Row] = []
        for supplier_id in sorted(by_supplier):
            order = create_purchase_order(
                db,
                actor=actor,
                supplier_id=supplier_id,
                notes=f"From optimisation run {run['reference']}",
            )
            for line in by_supplier[supplier_id]:
                add_purchase_order_line(
                    db,
                    actor=actor,
                    purchase_order_id=int(order["id"]),
                    sku=str(line["sku"]),
                    quantity=int(line["reorder_quantity"]),
                    unit_price_cents=int(line["unit_cost_cents"]),
                )
                conn.execute(
                    "UPDATE optimisation_lines SET purchase_order_id = ? WHERE id = ?",
                    (order["id"], line["id"]),
                )
            orders.append(
                {
                    "purchase_order_id": order["id"],
                    "reference": order["reference"],
                    "supplier_id": supplier_id,
                    "lines": len(by_supplier[supplier_id]),
                }
            )
        conn.execute(
            "UPDATE optimisation_runs SET status = 'applied', applied_by = ?,"
            " applied_at = ? WHERE id = ?",
            (actor, db.now_iso(), run_id),
        )
        db.audit(
            conn,
            actor,
            "optimisation.apply",
            "optimisation_run",
            run_id,
            {"orders": len(orders), "unplaced_lines": len(unplaced)},
        )
        result = _run_row(conn, run_id)
    result["purchase_orders"] = orders
    result["unplaced_lines"] = unplaced
    if not lines:
        result["note"] = "nothing to reorder at this service level"
    return result


def require_draft_run(db: Database, run_id: int) -> Row:
    """Shared guard for report helpers that only read draft runs."""
    with db.read() as conn:
        run = _run_row(conn, run_id)
    if run["status"] == "archived":
        raise ConflictError(
            f"optimisation run {run['reference']} is archived",
            code="optimisation_run_archived",
        )
    return run

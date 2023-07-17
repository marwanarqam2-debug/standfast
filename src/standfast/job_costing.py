"""Job costing: what a hire or job was expected to cost, and did.

Revenue for a hire is its live invoice subtotal when one exists
(ex-tax, credit notes deducted), otherwise the hire lines priced
over the chargeable weeks to the actual or expected end -- labelled
``revenue_basis`` either way, because an estimate and an invoice are
not the same kind of number.

Actual cost elements, each traceable to records:

* labour -- approved/paid timesheet entries on the hire's jobs
  (or the job itself);
* transport -- delivered deliveries for the hire/job at their
  snapped tariff charge, used as the internal cost of moving kit
  (it is also what the customer is charged; margin readers should
  know it is a transfer price, not a fuel bill);
* cross_hire -- period cost of cross-hire orders linked to the hire;
* subcontract -- agreed price of signed-off subcontractor work
  orders linked to the hire/job;
* damage -- completed repair orders sourced from the hire.

Estimates are stored per hire/job by element and compared element
by element; an element with no estimate compares against zero and
says so via ``estimate_recorded``.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.billing import chargeable_weeks
from standfast.errors import NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor

ELEMENTS = ("labour", "transport", "cross_hire", "subcontract", "damage")


def _half_up(value: Fraction) -> int:
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def set_cost_estimate(
    db: Database,
    *,
    actor: str,
    hire_id: int | None = None,
    job_id: int | None = None,
    labour_cents: int = 0,
    transport_cents: int = 0,
    materials_cents: int = 0,
    other_cents: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    if (hire_id is None) == (job_id is None):
        raise ValidationError(
            "exactly one of hire_id and job_id is required", code="estimate_subject"
        )
    for field, value in (
        ("labour estimate", labour_cents),
        ("transport estimate", transport_cents),
        ("materials estimate", materials_cents),
        ("other estimate", other_cents),
    ):
        require_non_negative_cents(value, field=field)
    with db.transaction() as conn:
        if (
            hire_id is not None
            and fetch_one(conn, "SELECT id FROM hires WHERE id = ?", (hire_id,)) is None
        ):
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        if (
            job_id is not None
            and fetch_one(conn, "SELECT id FROM jobs WHERE id = ?", (job_id,)) is None
        ):
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        subject = hire_id if hire_id is not None else job_id
        existing = _estimate_for(conn, "hire_id" if hire_id is not None else "job_id", subject or 0)
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO job_cost_estimates (hire_id, job_id, labour_cents,"
                " transport_cents, materials_cents, other_cents, notes, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    hire_id,
                    job_id,
                    labour_cents,
                    transport_cents,
                    materials_cents,
                    other_cents,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                ),
            )
            estimate_id = int(cursor.lastrowid or 0)
        else:
            estimate_id = int(existing["id"])
            conn.execute(
                "UPDATE job_cost_estimates SET labour_cents = ?, transport_cents = ?,"
                " materials_cents = ?, other_cents = ?, notes = ?, updated_by = ?,"
                " updated_at = ? WHERE id = ?",
                (
                    labour_cents,
                    transport_cents,
                    materials_cents,
                    other_cents,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                    estimate_id,
                ),
            )
        db.audit(
            conn,
            actor=actor,
            action="cost_estimate.set",
            entity_type="hire" if hire_id is not None else "job",
            entity_id=subject,
            detail={"estimate_id": estimate_id},
        )
        row = fetch_one(conn, "SELECT * FROM job_cost_estimates WHERE id = ?", (estimate_id,))
        assert row is not None
        return _decorate_estimate(row)


def _decorate_estimate(row: Row) -> Row:
    row["total_cents"] = (
        int(row["labour_cents"])
        + int(row["transport_cents"])
        + int(row["materials_cents"])
        + int(row["other_cents"])
    )
    return row


def _estimate_for(conn: sqlite3.Connection, column: str, subject: int) -> Row | None:
    if column == "hire_id":
        row = fetch_one(conn, "SELECT * FROM job_cost_estimates WHERE hire_id = ?", (subject,))
    else:
        row = fetch_one(conn, "SELECT * FROM job_cost_estimates WHERE job_id = ?", (subject,))
    return _decorate_estimate(row) if row is not None else None


def _sum(conn: sqlite3.Connection, sql: str, params: tuple[object, ...]) -> int:
    row = fetch_one(conn, sql, params)
    assert row is not None
    return int(row["cents"] or 0)


def _actual_elements(
    conn: sqlite3.Connection, *, hire_id: int | None, job_id: int | None
) -> dict[str, int]:
    if hire_id is not None:
        labour = _sum(
            conn,
            "SELECT SUM(e.cost_cents) AS cents FROM timesheet_entries e"
            " JOIN timesheets t ON t.id = e.timesheet_id"
            " JOIN jobs j ON j.id = e.job_id"
            " WHERE t.status IN ('approved', 'paid') AND j.hire_id = ?",
            (hire_id,),
        )
        transport = _sum(
            conn,
            "SELECT SUM(charge_cents) AS cents FROM deliveries"
            " WHERE status = 'delivered' AND hire_id = ?",
            (hire_id,),
        )
        cross = 0
        for row in fetch_all(
            conn,
            "SELECT received_quantity, weekly_rate_cents, period_from, period_to"
            " FROM cross_hire_orders WHERE hire_id = ? AND status != 'cancelled'",
            (hire_id,),
        ):
            weeks = chargeable_weeks(
                date.fromisoformat(str(row["period_from"])),
                date.fromisoformat(str(row["period_to"])),
            )
            cross += int(row["received_quantity"]) * int(row["weekly_rate_cents"]) * weeks
        subcontract = _sum(
            conn,
            "SELECT SUM(agreed_price_cents) AS cents FROM subcontractor_work_orders"
            " WHERE hire_id = ? AND signed_off_by IS NOT NULL",
            (hire_id,),
        )
        damage = _sum(
            conn,
            "SELECT SUM(total_cost_cents) AS cents FROM repair_orders"
            " WHERE source_hire_id = ? AND status IN ('completed', 'scrapped')",
            (hire_id,),
        )
    else:
        assert job_id is not None
        labour = _sum(
            conn,
            "SELECT SUM(e.cost_cents) AS cents FROM timesheet_entries e"
            " JOIN timesheets t ON t.id = e.timesheet_id"
            " WHERE t.status IN ('approved', 'paid') AND e.job_id = ?",
            (job_id,),
        )
        transport = _sum(
            conn,
            "SELECT SUM(charge_cents) AS cents FROM deliveries"
            " WHERE status = 'delivered' AND job_id = ?",
            (job_id,),
        )
        cross = 0
        subcontract = _sum(
            conn,
            "SELECT SUM(agreed_price_cents) AS cents FROM subcontractor_work_orders"
            " WHERE job_id = ? AND signed_off_by IS NOT NULL",
            (job_id,),
        )
        damage = 0
    return {
        "labour": labour,
        "transport": transport,
        "cross_hire": cross,
        "subcontract": subcontract,
        "damage": damage,
    }


def _compare(estimate: Row | None, actual: dict[str, int]) -> Row:
    estimated = {
        "labour": int(estimate["labour_cents"]) if estimate else 0,
        "transport": int(estimate["transport_cents"]) if estimate else 0,
        # Materials/other estimates have no direct actual element;
        # they compare against cross-hire+subcontract+damage combined
        # only in the total, never invented per element.
        "cross_hire": 0,
        "subcontract": 0,
        "damage": 0,
    }
    rows = [
        {
            "element": element,
            "estimated_cents": estimated[element],
            "actual_cents": actual[element],
            "variance_cents": actual[element] - estimated[element],
        }
        for element in ELEMENTS
    ]
    estimated_total = int(estimate["total_cents"]) if estimate else 0
    actual_total = sum(actual.values())
    return {
        "estimate_recorded": estimate is not None,
        "estimate": estimate,
        "elements": rows,
        "estimated_total_cents": estimated_total,
        "actual_total_cents": actual_total,
        "variance_cents": actual_total - estimated_total,
    }


def hire_costing(db: Database, hire_id: int) -> Row:
    with db.read() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        invoice = fetch_one(
            conn,
            "SELECT id, subtotal_cents FROM invoices WHERE hire_id = ? AND status = 'issued'"
            " ORDER BY id DESC LIMIT 1",
            (hire_id,),
        )
        if invoice is not None:
            credits = _sum(
                conn,
                "SELECT SUM(amount_cents) AS cents FROM credit_notes WHERE invoice_id = ?",
                (int(invoice["id"]),),
            )
            revenue = int(invoice["subtotal_cents"]) - credits
            basis = "invoice"
        else:
            end = date.fromisoformat(str(hire["actual_end_date"] or hire["expected_end_date"]))
            weeks = chargeable_weeks(date.fromisoformat(str(hire["start_date"])), end)
            revenue = (
                _sum(
                    conn,
                    "SELECT SUM(quantity * weekly_rate_cents) AS cents FROM hire_lines"
                    " WHERE hire_id = ?",
                    (hire_id,),
                )
                * weeks
            )
            basis = "hire_lines_estimate"
        actual = _actual_elements(conn, hire_id=hire_id, job_id=None)
        comparison = _compare(_estimate_for(conn, "hire_id", hire_id), actual)
    margin = revenue - comparison["actual_total_cents"]
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "status": hire["status"],
        "revenue_cents": revenue,
        "revenue_basis": basis,
        **comparison,
        "margin_cents": margin,
        "margin_bp": None if revenue == 0 else _half_up(Fraction(margin * 10000, revenue)),
    }


def job_costing(db: Database, job_id: int) -> Row:
    with db.read() as conn:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if job is None:
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        actual = _actual_elements(conn, hire_id=None, job_id=job_id)
        comparison = _compare(_estimate_for(conn, "job_id", job_id), actual)
    return {
        "job_id": job_id,
        "reference": job["reference"],
        "kind": job["kind"],
        "status": job["status"],
        "hire_id": job["hire_id"],
        **comparison,
    }


def margin_report(db: Database, *, limit: int = 50) -> Row:
    """Hires ranked by margin, worst first -- where money leaks."""
    if not 1 <= limit <= 500:
        raise ValidationError("limit must be between 1 and 500", code="limit_invalid")
    with db.read() as conn:
        hire_ids = [
            int(row["id"])
            for row in fetch_all(
                conn,
                "SELECT id FROM hires WHERE status NOT IN ('draft', 'cancelled') ORDER BY id",
            )
        ]
    rows = [hire_costing(db, hire_id) for hire_id in hire_ids]
    rows.sort(key=lambda row: (int(row["margin_cents"]), int(row["hire_id"])))
    return {
        "hires": rows[:limit],
        "hire_count": len(rows),
        "total_revenue_cents": sum(int(row["revenue_cents"]) for row in rows),
        "total_actual_cost_cents": sum(int(row["actual_total_cents"]) for row in rows),
        "total_margin_cents": sum(int(row["margin_cents"]) for row in rows),
    }

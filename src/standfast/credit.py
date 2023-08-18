"""Customer credit scoring from payment behaviour.

The score is 0-1000, five documented components, exact rational
arithmetic (``Fraction``), each component rounded half-up to whole
points and bounded by construction -- never clamped after the fact:

* timeliness, 400: settled invoices' average days paid after the due
  date; on time scores 400, sixty days late on average scores 0.
  Issued but never settled scores a neutral 200 (unproven).
* overdue frequency, 200: share of issued invoices that were ever
  overdue (settled late, or open past due at ``as_of``).
* utilisation, 200: outstanding against the credit limit; unused
  scores 200, at or over the limit scores 0. No limit set scores a
  neutral 100 -- the operator has not expressed a view.
* tenure, 100: two years as a customer scores the full 100.
* volume, 100: twelve settled invoices score the full 100.

Bands: strong >= 800, good >= 650, watch >= 500, poor below. A
customer with no issued invoices has no score (``insufficient_history``)
rather than a flattering invented one. The recommended limit is the
average monthly invoicing over the last 180 days times a band factor
(strong 3, good 2, watch 1, poor 1/2); with no recent invoicing the
current limit stands. Scores advise; they only block reserving when
the operator enables ``credit.block_poor_score``.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ConflictError, NotFoundError
from standfast.receivables import outstanding_balance_cents
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor

_BAND_FACTORS: dict[str, Fraction] = {
    "strong": Fraction(3),
    "good": Fraction(2),
    "watch": Fraction(1),
    "poor": Fraction(1, 2),
}


def _points(value: Fraction) -> int:
    """Round half-up; inputs are bounded by construction to [0, cap]."""
    return int(value + Fraction(1, 2))


def band_for_score(score: int) -> str:
    if score >= 800:
        return "strong"
    if score >= 650:
        return "good"
    if score >= 500:
        return "watch"
    return "poor"


def compute_credit(conn: sqlite3.Connection, customer_id: int, *, as_of: date) -> Row:
    """Score one customer as of a date, without persisting anything."""
    customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if customer is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    invoices = fetch_all(
        conn,
        "SELECT i.id, i.issued_on, i.due_on, i.total_cents,"
        " COALESCE((SELECT SUM(amount_cents) FROM payments p"
        "           WHERE p.invoice_id = i.id AND p.paid_on <= ?), 0) AS paid_cents,"
        " COALESCE((SELECT SUM(amount_cents) FROM credit_notes cn"
        "           WHERE cn.invoice_id = i.id AND cn.issued_on <= ?), 0) AS credited_cents,"
        " (SELECT MAX(paid_on) FROM payments p"
        "   WHERE p.invoice_id = i.id AND p.paid_on <= ?) AS last_paid_on"
        " FROM invoices i WHERE i.customer_id = ? AND i.status = 'issued'"
        "   AND i.issued_on <= ? ORDER BY i.issued_on, i.id",
        (as_of.isoformat(), as_of.isoformat(), as_of.isoformat(), customer_id, as_of.isoformat()),
    )
    limit = int(customer["credit_limit_cents"])
    outstanding = outstanding_balance_cents(conn, customer_id)
    base: Row = {
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "as_of": as_of.isoformat(),
        "issued_invoices": len(invoices),
        "outstanding_cents": outstanding,
        "credit_limit_cents": limit,
    }
    if not invoices:
        return {
            **base,
            "score": None,
            "band": "insufficient_history",
            "timeliness_points": 0,
            "overdue_points": 0,
            "utilisation_points": 0,
            "tenure_points": 0,
            "volume_points": 0,
            "settled_invoices": 0,
            "overdue_invoices": 0,
            "average_days_to_pay": None,
            "average_late_days": None,
            "recommended_limit_cents": limit,
        }
    settled: list[tuple[int, int]] = []  # (days to pay, late days)
    overdue = 0
    for invoice in invoices:
        balance = (
            int(invoice["total_cents"])
            - int(invoice["paid_cents"])
            - int(invoice["credited_cents"])
        )
        due = date.fromisoformat(str(invoice["due_on"]))
        if balance <= 0:
            last_paid = invoice["last_paid_on"]
            settled_on = date.fromisoformat(str(last_paid)) if last_paid else due
            issued = date.fromisoformat(str(invoice["issued_on"]))
            late = max((settled_on - due).days, 0)
            settled.append(((settled_on - issued).days, late))
            if late > 0:
                overdue += 1
        elif due < as_of:
            overdue += 1
    if settled:
        average_late = Fraction(sum(late for _, late in settled), len(settled))
        timeliness = _points(Fraction(400) * max(Fraction(0), 1 - average_late / 60))
        average_days: float | None = float(Fraction(sum(days for days, _ in settled), len(settled)))
        average_late_value: float | None = float(average_late)
    else:
        timeliness = 200
        average_days = None
        average_late_value = None
    overdue_points = _points(Fraction(200) * (1 - Fraction(overdue, len(invoices))))
    if limit > 0:
        utilisation = Fraction(outstanding, limit)
        utilisation_points = _points(Fraction(200) * max(Fraction(0), 1 - utilisation))
    else:
        utilisation_points = 100
    created = date.fromisoformat(str(customer["created_at"])[:10])
    tenure_days = max((as_of - created).days, 0)
    tenure_points = _points(Fraction(100) * min(Fraction(1), Fraction(tenure_days, 730)))
    volume_points = _points(Fraction(100) * min(Fraction(1), Fraction(len(settled), 12)))
    score = timeliness + overdue_points + utilisation_points + tenure_points + volume_points
    band = band_for_score(score)
    recent_from = (as_of - timedelta(days=180)).isoformat()
    recent = fetch_one(
        conn,
        "SELECT COALESCE(SUM(total_cents), 0) AS invoiced FROM invoices"
        " WHERE customer_id = ? AND status = 'issued'"
        "   AND issued_on > ? AND issued_on <= ?",
        (customer_id, recent_from, as_of.isoformat()),
    )
    assert recent is not None
    invoiced_recent = int(recent["invoiced"])
    if invoiced_recent > 0:
        monthly = Fraction(invoiced_recent, 6)
        recommended = _points(monthly * _BAND_FACTORS[band])
    else:
        recommended = limit
    return {
        **base,
        "score": score,
        "band": band,
        "timeliness_points": timeliness,
        "overdue_points": overdue_points,
        "utilisation_points": utilisation_points,
        "tenure_points": tenure_points,
        "volume_points": volume_points,
        "settled_invoices": len(settled),
        "overdue_invoices": overdue,
        "average_days_to_pay": average_days,
        "average_late_days": average_late_value,
        "recommended_limit_cents": recommended,
    }


def score_customer(db: Database, customer_id: int, *, as_of: date) -> Row:
    with db.read() as conn:
        return compute_credit(conn, customer_id, as_of=as_of)


def snapshot_credit(db: Database, *, actor: str, customer_id: int, as_of: date) -> Row:
    """Persist a score snapshot for the record."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        result = compute_credit(conn, customer_id, as_of=as_of)
        cursor = conn.execute(
            "INSERT INTO credit_score_snapshots"
            " (customer_id, as_of, score, band, timeliness_points, overdue_points,"
            "  utilisation_points, tenure_points, volume_points, issued_invoices,"
            "  settled_invoices, overdue_invoices, outstanding_cents, credit_limit_cents,"
            "  recommended_limit_cents, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                as_of.isoformat(),
                result["score"],
                result["band"],
                result["timeliness_points"],
                result["overdue_points"],
                result["utilisation_points"],
                result["tenure_points"],
                result["volume_points"],
                result["issued_invoices"],
                result["settled_invoices"],
                result["overdue_invoices"],
                result["outstanding_cents"],
                result["credit_limit_cents"],
                result["recommended_limit_cents"],
                actor,
                db.now_iso(),
            ),
        )
        snapshot_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="credit.snapshot",
            entity_type="customer",
            entity_id=customer_id,
            detail={"score": result["score"], "band": result["band"], "as_of": as_of.isoformat()},
        )
        row = fetch_one(conn, "SELECT * FROM credit_score_snapshots WHERE id = ?", (snapshot_id,))
        assert row is not None
        return row


def credit_history(db: Database, customer_id: int) -> list[Row]:
    with db.read() as conn:
        if not fetch_one(conn, "SELECT id FROM customers WHERE id = ?", (customer_id,)):
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        return fetch_all(
            conn,
            "SELECT * FROM credit_score_snapshots WHERE customer_id = ? ORDER BY as_of, id",
            (customer_id,),
        )


def credit_watchlist(db: Database, *, as_of: date) -> list[Row]:
    """Customers to watch: low score, overdue now, or near the limit."""
    with db.read() as conn:
        watch_score = int(setting_value(db, "credit.watch_score"))
        customers = fetch_all(conn, "SELECT id FROM customers WHERE status = 'active' ORDER BY id")
        rows: list[Row] = []
        for customer in customers:
            result = compute_credit(conn, int(customer["id"]), as_of=as_of)
            if result["score"] is None:
                continue
            reasons: list[str] = []
            if int(result["score"]) < watch_score:
                reasons.append("score_below_watch")
            overdue_now = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM invoices i"
                " WHERE i.customer_id = ? AND i.status = 'issued' AND i.due_on < ?"
                "   AND i.total_cents"
                "       - (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
                "           WHERE p.invoice_id = i.id)"
                "       - (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
                "           WHERE cn.invoice_id = i.id) > 0",
                (customer["id"], as_of.isoformat()),
            )
            assert overdue_now is not None
            if int(overdue_now["n"]) > 0:
                reasons.append("overdue_now")
            limit = int(result["credit_limit_cents"])
            if limit > 0 and int(result["outstanding_cents"]) * 10000 > limit * 9000:
                reasons.append("utilisation_over_90_percent")
            if reasons:
                rows.append({**result, "reasons": reasons})
        rows.sort(key=lambda row: int(row["score"]))
        return rows


def credit_advisory(conn: sqlite3.Connection, customer_id: int, *, as_of: date) -> Row | None:
    """Advisory for reserving: present only when worth a human look."""
    result = compute_credit(conn, customer_id, as_of=as_of)
    if result["band"] not in ("watch", "poor"):
        return None
    return {
        "score": result["score"],
        "band": result["band"],
        "recommended_limit_cents": result["recommended_limit_cents"],
        "outstanding_cents": result["outstanding_cents"],
        "message": (
            f"customer credit band is {result['band']} "
            f"(score {result['score']}); recommended limit "
            f"{result['recommended_limit_cents']} cents"
        ),
    }


def apply_recommended_limit(db: Database, *, actor: str, customer_id: int, as_of: date) -> Row:
    """Set the customer's limit to the recommended one, audited.

    Refuses on insufficient history: no evidence, no change. The
    snapshot is taken in the same transaction so the limit change
    always has its justification on record.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        result = compute_credit(conn, customer_id, as_of=as_of)
        if result["score"] is None:
            raise ConflictError(
                "insufficient payment history to recommend a limit change",
                code="credit_insufficient_history",
            )
        old_limit = int(result["credit_limit_cents"])
        new_limit = int(result["recommended_limit_cents"])
        conn.execute(
            "UPDATE customers SET credit_limit_cents = ? WHERE id = ?",
            (new_limit, customer_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="credit.apply_recommended_limit",
            entity_type="customer",
            entity_id=customer_id,
            detail={
                "old_limit_cents": old_limit,
                "new_limit_cents": new_limit,
                "score": result["score"],
                "band": result["band"],
                "as_of": as_of.isoformat(),
            },
        )
    snapshot = snapshot_credit(db, actor=actor, customer_id=customer_id, as_of=as_of)
    return {**result, "applied_limit_cents": new_limit, "snapshot_id": snapshot["id"]}


def snapshot_all_customers(db: Database, *, actor: str, as_of: date) -> list[Row]:
    """Snapshot every active customer; the monthly credit review run."""
    actor = require_actor(actor)
    with db.read() as conn:
        customer_ids = [
            int(row["id"])
            for row in fetch_all(
                conn, "SELECT id FROM customers WHERE status = 'active' ORDER BY id"
            )
        ]
    return [
        snapshot_credit(db, actor=actor, customer_id=customer_id, as_of=as_of)
        for customer_id in customer_ids
    ]


def credit_trend(db: Database, customer_id: int) -> list[Row]:
    """Snapshot history with score movement since the previous snapshot."""
    rows = credit_history(db, customer_id)
    previous: int | None = None
    for row in rows:
        score = row["score"]
        row["score_delta"] = None if score is None or previous is None else int(score) - previous
        if score is not None:
            previous = int(score)
    return rows


def credit_band_distribution(db: Database) -> list[Row]:
    """Latest snapshot per customer, counted by band with exposure."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.band, COUNT(*) AS customers,"
            " SUM(s.outstanding_cents) AS outstanding_cents,"
            " SUM(s.credit_limit_cents) AS credit_limit_cents,"
            " SUM(s.recommended_limit_cents) AS recommended_limit_cents"
            " FROM credit_score_snapshots s"
            " WHERE s.id = (SELECT MAX(s2.id) FROM credit_score_snapshots s2"
            "               WHERE s2.customer_id = s.customer_id)"
            " GROUP BY s.band",
        )
    order = {"strong": 0, "good": 1, "watch": 2, "poor": 3, "insufficient_history": 4}
    rows.sort(key=lambda row: order[str(row["band"])])
    return rows

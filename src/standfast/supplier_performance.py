"""Supplier performance: an exact scorecard and review cases.

The score is derived live from the purchasing record, never
entered by hand, in three legs with stated weights:

* **lead adherence** (4000bp) -- completed orders whose last
  receipt landed on or before the expected date, over completed
  orders that had an expected date;
* **quality** (3500bp) -- received units not rejected at the
  gate, over received units. A supplier with no receipts has no
  quality leg; it is ``None``, not a perfect score;
* **price stability** (2500bp) -- 10000 minus the amount-weighted
  absolute variance, in basis points, between purchase-order
  line prices and the supplier's current price list. Lines with
  no current price, or a current price of zero, carry no signal
  and are excluded, named in the counts.

Legs that have no data drop out and the remaining weights
renormalise; a supplier with no legs at all scores ``None``.
All arithmetic is exact ``Fraction`` until the final half-up
basis point, so the score can be recomputed by hand from the
counts printed beside it.

A review case snapshots the score at opening. The decision --
preferred, approved, watch or suspend -- is segregated from
whoever opened the case, in the service and in the schema, and
states its reason. The case changes no prices and blocks no
orders by itself; it is the recorded judgement a buyer reads
before placing the next one.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.dates import age_bucket
from standfast.errors import ConflictError, ValidationError
from standfast.money import basis_points, round_half_up
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.suppliers import supplier_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_segregated,
    require_status,
    require_text,
)

REVIEW_STATUSES = ("open", "decided", "cancelled")
REVIEW_DECISIONS = ("preferred", "approved", "watch", "suspend")
_LEAD_WEIGHT = 4000
_QUALITY_WEIGHT = 3500
_PRICE_WEIGHT = 2500


def _band(score_bp: int | None) -> str | None:
    if score_bp is None:
        return None
    if score_bp >= 8500:
        return "preferred"
    if score_bp >= 7000:
        return "approved"
    if score_bp >= 5000:
        return "watch"
    return "suspend_candidate"


def _scorecard(conn: sqlite3.Connection, supplier: Row) -> Row:
    supplier_id = int(supplier["id"])
    lead = fetch_one(
        conn,
        "WITH receipts AS ("
        " SELECT purchase_order_id, MAX(received_on) AS last_received_on"
        " FROM goods_receipts GROUP BY purchase_order_id)"
        " SELECT COUNT(*) AS completed,"
        "  SUM(CASE WHEN r.last_received_on <= po.expected_on THEN 1 ELSE 0 END)"
        "    AS on_time"
        " FROM purchase_orders po JOIN receipts r ON r.purchase_order_id = po.id"
        " WHERE po.supplier_id = ? AND po.status = 'received'"
        "  AND po.expected_on IS NOT NULL",
        (supplier_id,),
    )
    completed = int(lead["completed"]) if lead else 0
    on_time = int(lead["on_time"] or 0) if lead else 0
    quality = fetch_one(
        conn,
        "SELECT COALESCE(SUM(grl.quantity), 0) AS received,"
        " COALESCE(SUM(grl.rejected_quantity), 0) AS rejected"
        " FROM goods_receipt_lines grl"
        " JOIN goods_receipts gr ON gr.id = grl.goods_receipt_id"
        " JOIN purchase_orders po ON po.id = gr.purchase_order_id"
        " WHERE po.supplier_id = ?",
        (supplier_id,),
    )
    received = int(quality["received"]) if quality else 0
    rejected = int(quality["rejected"]) if quality else 0
    price_lines = fetch_all(
        conn,
        "SELECT pol.quantity, pol.unit_price_cents AS ordered_cents,"
        " sc.unit_price_cents AS current_cents"
        " FROM purchase_order_lines pol"
        " JOIN purchase_orders po ON po.id = pol.purchase_order_id"
        " LEFT JOIN supplier_components sc"
        "   ON sc.supplier_id = po.supplier_id"
        "  AND sc.component_id = pol.component_id AND sc.status = 'active'"
        " WHERE po.supplier_id = ? AND po.sent_on IS NOT NULL"
        "  AND po.status != 'cancelled'",
        (supplier_id,),
    )
    weighted_variance = Fraction(0)
    priced_amount = 0
    unpriced_lines = 0
    for line in price_lines:
        current = line["current_cents"]
        if current is None or int(current) <= 0:
            unpriced_lines += 1
            continue
        amount = int(line["quantity"]) * int(line["ordered_cents"])
        variance_bp = Fraction(
            abs(int(line["ordered_cents"]) - int(current)) * 10_000, int(current)
        )
        weighted_variance += variance_bp * amount
        priced_amount += amount
    lead_bp = basis_points(on_time, completed)
    quality_bp = basis_points(received - rejected, received)
    price_bp = (
        max(0, 10_000 - round_half_up(weighted_variance / priced_amount))
        if priced_amount > 0
        else None
    )
    legs = [
        (lead_bp, _LEAD_WEIGHT),
        (quality_bp, _QUALITY_WEIGHT),
        (price_bp, _PRICE_WEIGHT),
    ]
    present = [(bp, weight) for bp, weight in legs if bp is not None]
    score_bp = (
        round_half_up(
            Fraction(
                sum(bp * weight for bp, weight in present),
                sum(weight for _, weight in present),
            )
        )
        if present
        else None
    )
    return {
        "supplier_id": supplier_id,
        "supplier_name": supplier["name"],
        "supplier_status": supplier["status"],
        "score_bp": score_bp,
        "band": _band(score_bp),
        "lead_bp": lead_bp,
        "completed_orders": completed,
        "on_time_orders": on_time,
        "quality_bp": quality_bp,
        "received_quantity": received,
        "rejected_quantity": rejected,
        "price_bp": price_bp,
        "priced_amount_cents": priced_amount,
        "unpriced_lines": unpriced_lines,
        "weights_bp": {
            "lead": _LEAD_WEIGHT,
            "quality": _QUALITY_WEIGHT,
            "price": _PRICE_WEIGHT,
        },
    }


def supplier_scorecard(db: Database, supplier_id: int) -> Row:
    """One supplier's exact scorecard with its counts."""
    with db.read() as conn:
        return _scorecard(conn, supplier_row(conn, supplier_id))


def supplier_ranking(db: Database, *, include_inactive: bool = False) -> list[Row]:
    """Suppliers ranked by score; unscored last, never invented."""
    with db.read() as conn:
        suppliers = fetch_all(
            conn,
            "SELECT * FROM suppliers WHERE (? OR status = 'active') ORDER BY name",
            (1 if include_inactive else 0,),
        )
        cards = [_scorecard(conn, supplier) for supplier in suppliers]
    cards.sort(
        key=lambda card: (
            card["score_bp"] is None,
            -(card["score_bp"] or 0),
            str(card["supplier_name"]),
        )
    )
    for position, card in enumerate(cards, 1):
        card["rank"] = position if card["score_bp"] is not None else None
    return cards


_CASE_SELECT = (
    "SELECT rc.*, s.name AS supplier_name, s.status AS supplier_status"
    " FROM supplier_review_cases rc JOIN suppliers s ON s.id = rc.supplier_id"
)


def review_case_row(conn: sqlite3.Connection, case_id: int) -> Row:
    return require_row(
        conn,
        _CASE_SELECT + " WHERE rc.id = ?",
        (case_id,),
        f"supplier review case {case_id} does not exist",
        code="supplier_review_not_found",
    )


def open_supplier_review(
    db: Database,
    *,
    actor: str,
    supplier_id: int,
    opened_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Open a review, snapshotting today's derived score."""
    actor = require_actor(actor)
    opened = opened_on or date.today()
    with db.transaction() as conn:
        supplier = supplier_row(conn, supplier_id)
        existing = fetch_one(
            conn,
            "SELECT reference FROM supplier_review_cases WHERE supplier_id = ? AND status = 'open'",
            (supplier_id,),
        )
        if existing is not None:
            raise ConflictError(
                f"supplier {supplier['name']!r} already has open review {existing['reference']}",
                code="supplier_review_open",
            )
        card = _scorecard(conn, supplier)
        cursor = conn.execute(
            "INSERT INTO supplier_review_cases"
            " (reference, supplier_id, opened_on, opened_by, score_bp, notes,"
            "  created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                supplier_id,
                opened.isoformat(),
                actor,
                card["score_bp"],
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        case_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "supplier_review_cases", case_id, "SREV")
        db.audit(
            conn,
            actor,
            "supplier_review.open",
            "supplier_review_case",
            case_id,
            {
                "reference": reference,
                "supplier": supplier["name"],
                "score_bp": card["score_bp"],
            },
        )
        row = review_case_row(conn, case_id)
        row["scorecard"] = card
        return row


def get_supplier_review(db: Database, case_id: int) -> Row:
    with db.read() as conn:
        row = review_case_row(conn, case_id)
        row["scorecard"] = _scorecard(conn, supplier_row(conn, int(row["supplier_id"])))
        return row


def list_supplier_reviews(
    db: Database, *, status: str | None = None, supplier_id: int | None = None
) -> list[Row]:
    return filtered_rows(
        db,
        _CASE_SELECT,
        filters={
            "rc.status = ?": choice_or_none(status, REVIEW_STATUSES, field="review status"),
            "rc.supplier_id = ?": supplier_id,
        },
        suffix=" ORDER BY rc.opened_on, rc.id",
    )


def decide_supplier_review(
    db: Database,
    *,
    actor: str,
    case_id: int,
    decision: str,
    reason: str,
    decided_on: date | None = None,
) -> Row:
    """Decide a review; segregated from whoever opened it."""
    actor = require_actor(actor)
    require_choice(decision, REVIEW_DECISIONS, field="review decision")
    clean_reason = require_text(reason, field="decision reason")
    decided = decided_on or date.today()
    with db.transaction() as conn:
        case = review_case_row(conn, case_id)
        require_status(
            case,
            ("open",),
            label="supplier review",
            tail=" and cannot be decided",
            code="supplier_review_transition_invalid",
        )
        require_segregated(
            actor,
            case["opened_by"],
            f"review {case['reference']} was opened by {case['opened_by']};"
            " the decision must come from someone else",
            code="supplier_review_segregated",
        )
        if decided.isoformat() < str(case["opened_on"]):
            raise ValidationError(
                f"decision date {decided.isoformat()} is before the review"
                f" opened {case['opened_on']}",
                code="supplier_review_decided_before_open",
            )
        conn.execute(
            "UPDATE supplier_review_cases SET status = 'decided', decision = ?,"
            " decided_on = ?, decided_by = ?, decision_reason = ? WHERE id = ?",
            (decision, decided.isoformat(), actor, clean_reason, case_id),
        )
        db.audit(
            conn,
            actor,
            "supplier_review.decide",
            "supplier_review_case",
            case_id,
            {
                "reference": case["reference"],
                "supplier": case["supplier_name"],
                "decision": decision,
                "score_bp": case["score_bp"],
            },
        )
        return review_case_row(conn, case_id)


def cancel_supplier_review(db: Database, *, actor: str, case_id: int, reason: str) -> Row:
    """Cancel an open review opened in error, reason recorded."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        case = review_case_row(conn, case_id)
        require_status(
            case,
            ("open",),
            label="supplier review",
            tail=" and cannot be cancelled",
            code="supplier_review_transition_invalid",
        )
        conn.execute(
            "UPDATE supplier_review_cases SET status = 'cancelled',"
            " decision_reason = ? WHERE id = ?",
            (clean_reason, case_id),
        )
        db.audit(
            conn,
            actor,
            "supplier_review.cancel",
            "supplier_review_case",
            case_id,
            {"reference": case["reference"], "reason": clean_reason},
        )
        return review_case_row(conn, case_id)


def supplier_review_summary(db: Database) -> Row:
    """Open reviews and decided outcomes by decision."""
    with db.read() as conn:
        counts = fetch_all(
            conn,
            "SELECT status, decision, COUNT(*) AS n FROM supplier_review_cases"
            " GROUP BY status, decision",
        )
        open_cases = fetch_all(
            conn, _CASE_SELECT + " WHERE rc.status = 'open' ORDER BY rc.opened_on, rc.id"
        )
    by_decision = {decision: 0 for decision in REVIEW_DECISIONS}
    decided = cancelled = 0
    for row in counts:
        if row["status"] == "decided":
            decided += int(row["n"])
            by_decision[str(row["decision"])] = int(row["n"])
        elif row["status"] == "cancelled":
            cancelled += int(row["n"])
    return {
        "open": len(open_cases),
        "decided": decided,
        "cancelled": cancelled,
        "by_decision": by_decision,
        "open_cases": open_cases,
    }


def supplier_review_ageing(db: Database, *, as_of: date | None = None) -> Row:
    """Open reviews by age bucket, oldest first.

    Buckets are stated edges (0-7, 8-30, 31-60, over 60 days);
    a review opened in the future relative to ``as_of`` counts
    in the youngest bucket with its negative age stated, never
    silently clamped to zero.
    """
    effective = as_of or date.today()
    rows = list_supplier_reviews(db, status="open")
    buckets = {"0_7": 0, "8_30": 0, "31_60": 0, "over_60": 0}
    aged = []
    for row in rows:
        days = (effective - date.fromisoformat(str(row["opened_on"]))).days
        bucket = age_bucket(days, (("0_7", 7), ("8_30", 30), ("31_60", 60), ("over_60", None)))
        buckets[bucket] += 1
        aged.append({**row, "days_open": days, "ageing_bucket": bucket})
    aged.sort(key=lambda r: (-int(r["days_open"]), int(r["id"])))
    return {"as_of": effective.isoformat(), "buckets": buckets, "open_cases": aged}

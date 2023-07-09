"""Tenders: bid opportunities, bid/no-bid scoring, win/loss analysis.

A tender moves draft -> submitted -> won/lost, or is withdrawn from
draft/submitted. Deciding requires the decision date, losing requires
a reason -- the analysis is only as honest as the record, so the
record is not allowed to be vague. Estimates (value, win probability,
deadline) can be revised while the tender is live; once decided they
are history and stop changing, so win/loss analysis compares what was
believed at the time, not what is believed now.

The bid/no-bid checklist is weighted criteria scored 0-5. The
assessment is the weighted score in basis points of the maximum,
with a documented recommendation: at least 7000 bp bid, 5000-6999
marginal, below 5000 no-bid. An incomplete checklist (any unscored
item) has no recommendation -- a partial score presented as a verdict
would be exactly the kind of quiet default this system refuses.

Weighted pipeline value is estimated value times win probability,
rounded half-up to the cent, per tender, then summed.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text

TENDER_STATUSES = ("draft", "submitted", "won", "lost", "withdrawn")
OPEN_STATUSES = ("draft", "submitted")

BID_THRESHOLD_BP = 7000
MARGINAL_THRESHOLD_BP = 5000

DEFAULT_CHECKLIST: tuple[tuple[str, int], ...] = (
    ("expected margin", 10),
    ("crew and stock capacity", 8),
    ("customer relationship", 6),
    ("technical risk", 8),
    ("competition intensity", 5),
    ("payment terms", 6),
)


def _half_up(value: Fraction) -> int:
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def weighted_value_cents(estimated_value_cents: int, win_probability_bp: int) -> int:
    """Estimated value weighted by win probability, half-up cents."""
    return _half_up(Fraction(estimated_value_cents * win_probability_bp, 10000))


def _require_probability(win_probability_bp: int) -> None:
    if not 0 <= win_probability_bp <= 10000:
        raise ValidationError(
            "win probability must be between 0 and 10000 basis points",
            code="win_probability_invalid",
        )


def _tender_row(conn: sqlite3.Connection, tender_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT t.*, c.name AS customer_name FROM tenders t"
        " JOIN customers c ON c.id = t.customer_id WHERE t.id = ?",
        (tender_id,),
    )
    if row is None:
        raise NotFoundError(f"tender {tender_id} does not exist", code="tender_not_found")
    row["weighted_value_cents"] = weighted_value_cents(
        int(row["estimated_value_cents"]), int(row["win_probability_bp"])
    )
    return row


def _checklist(conn: sqlite3.Connection, tender_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM tender_checklist_items WHERE tender_id = ? ORDER BY id",
        (tender_id,),
    )


def bid_assessment(items: list[Row]) -> Row:
    """Weighted checklist score and recommendation (see module doc)."""
    scored = [item for item in items if item["score"] is not None]
    total_weight = sum(int(item["weight"]) for item in items)
    scored_weight = sum(int(item["weight"]) for item in scored)
    score_bp: int | None = None
    if scored_weight:
        earned = sum(int(item["weight"]) * int(item["score"]) for item in scored)
        score_bp = _half_up(Fraction(earned * 10000, scored_weight * 5))
    complete = bool(items) and len(scored) == len(items)
    recommendation: str | None = None
    if complete and score_bp is not None:
        if score_bp >= BID_THRESHOLD_BP:
            recommendation = "bid"
        elif score_bp >= MARGINAL_THRESHOLD_BP:
            recommendation = "marginal"
        else:
            recommendation = "no_bid"
    return {
        "item_count": len(items),
        "scored_count": len(scored),
        "total_weight": total_weight,
        "scored_weight": scored_weight,
        "score_bp": score_bp,
        "complete": complete,
        "recommendation": recommendation,
        "bid_threshold_bp": BID_THRESHOLD_BP,
        "marginal_threshold_bp": MARGINAL_THRESHOLD_BP,
    }


def create_tender(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    title: str,
    deadline_date: date,
    estimated_value_cents: int = 0,
    win_probability_bp: int = 0,
    site_id: int | None = None,
    description: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="tender title")
    require_non_negative_cents(estimated_value_cents, field="estimated value")
    _require_probability(win_probability_bp)
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT id, status FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if customer["status"] == "closed":
            raise ConflictError(
                f"customer {customer_id} is closed and cannot be tendered to",
                code="customer_closed",
            )
        if site_id is not None:
            site = fetch_one(conn, "SELECT id FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
        cursor = conn.execute(
            "INSERT INTO tenders (reference, customer_id, site_id, title, description,"
            " deadline_date, estimated_value_cents, win_probability_bp, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                site_id,
                clean_title,
                optional_text(description, field="description"),
                deadline_date.isoformat(),
                estimated_value_cents,
                win_probability_bp,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        tender_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "tenders", tender_id, "TEN")
        db.audit(
            conn,
            actor=actor,
            action="tender.create",
            entity_type="tender",
            entity_id=tender_id,
            detail={"title": clean_title, "deadline_date": deadline_date.isoformat()},
        )
        return _tender_row(conn, tender_id)


def get_tender(db: Database, tender_id: int) -> Row:
    with db.read() as conn:
        row = _tender_row(conn, tender_id)
        items = _checklist(conn, tender_id)
    row["checklist"] = items
    row["assessment"] = bid_assessment(items)
    return row


def list_tenders(
    db: Database,
    *,
    status: str | None = None,
    customer_id: int | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, TENDER_STATUSES, field="tender status")
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("t.status = ?")
        params.append(status)
    if customer_id is not None:
        clauses.append("t.customer_id = ?")
        params.append(customer_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.*, c.name AS customer_name FROM tenders t"  # noqa: S608 - fixed clauses
            f" JOIN customers c ON c.id = t.customer_id{where}"
            " ORDER BY t.deadline_date, t.id",
            tuple(params),
        )
    for row in rows:
        row["weighted_value_cents"] = weighted_value_cents(
            int(row["estimated_value_cents"]), int(row["win_probability_bp"])
        )
    return rows


def revise_tender_estimate(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    estimated_value_cents: int | None = None,
    win_probability_bp: int | None = None,
    deadline_date: date | None = None,
) -> Row:
    """Revise value/probability/deadline while the tender is live."""
    actor = require_actor(actor)
    if estimated_value_cents is None and win_probability_bp is None and deadline_date is None:
        raise ValidationError("nothing to revise", code="tender_revise_empty")
    if estimated_value_cents is not None:
        require_non_negative_cents(estimated_value_cents, field="estimated value")
    if win_probability_bp is not None:
        _require_probability(win_probability_bp)
    with db.transaction() as conn:
        tender = _tender_row(conn, tender_id)
        if tender["status"] not in OPEN_STATUSES:
            raise StateError(
                f"tender {tender_id} is {tender['status']}; its estimate is history",
                code="tender_not_open",
            )
        conn.execute(
            "UPDATE tenders SET estimated_value_cents = ?, win_probability_bp = ?,"
            " deadline_date = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (
                tender["estimated_value_cents"]
                if estimated_value_cents is None
                else estimated_value_cents,
                tender["win_probability_bp"] if win_probability_bp is None else win_probability_bp,
                tender["deadline_date"] if deadline_date is None else deadline_date.isoformat(),
                actor,
                db.now_iso(),
                tender_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="tender.revise_estimate",
            entity_type="tender",
            entity_id=tender_id,
            detail={
                "estimated_value_cents": estimated_value_cents,
                "win_probability_bp": win_probability_bp,
                "deadline_date": deadline_date.isoformat() if deadline_date else None,
            },
        )
        return _tender_row(conn, tender_id)


def add_checklist_item(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    criterion: str,
    weight: int,
) -> Row:
    actor = require_actor(actor)
    clean = require_text(criterion, field="criterion")
    if not 1 <= weight <= 10:
        raise ValidationError("weight must be between 1 and 10", code="checklist_weight_invalid")
    with db.transaction() as conn:
        tender = _tender_row(conn, tender_id)
        if tender["status"] not in OPEN_STATUSES:
            raise StateError(
                f"tender {tender_id} is {tender['status']}; its checklist is history",
                code="tender_not_open",
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM tender_checklist_items WHERE tender_id = ? AND criterion = ?",
            (tender_id, clean),
        )
        if existing is not None:
            raise ConflictError(
                f"criterion {clean!r} already exists on tender {tender_id}",
                code="checklist_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO tender_checklist_items (tender_id, criterion, weight,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (tender_id, clean, weight, actor, db.now_iso()),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="tender.checklist_add",
            entity_type="tender",
            entity_id=tender_id,
            detail={"criterion": clean, "weight": weight},
        )
        row = fetch_one(conn, "SELECT * FROM tender_checklist_items WHERE id = ?", (item_id,))
        assert row is not None
        return row


def install_default_checklist(db: Database, *, actor: str, tender_id: int) -> Row:
    """Add the standard bid/no-bid criteria; idempotent per criterion."""
    actor = require_actor(actor)
    with db.read() as conn:
        existing = {str(item["criterion"]) for item in _checklist(conn, tender_id)}
    installed = 0
    for criterion, weight in DEFAULT_CHECKLIST:
        if criterion not in existing:
            add_checklist_item(
                db, actor=actor, tender_id=tender_id, criterion=criterion, weight=weight
            )
            installed += 1
    result = get_tender(db, tender_id)
    result["installed"] = installed
    return result


def score_checklist_item(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    criterion: str,
    score: int,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean = require_text(criterion, field="criterion")
    if not 0 <= score <= 5:
        raise ValidationError("score must be between 0 and 5", code="checklist_score_invalid")
    with db.transaction() as conn:
        tender = _tender_row(conn, tender_id)
        if tender["status"] not in OPEN_STATUSES:
            raise StateError(
                f"tender {tender_id} is {tender['status']}; its checklist is history",
                code="tender_not_open",
            )
        item = fetch_one(
            conn,
            "SELECT id FROM tender_checklist_items WHERE tender_id = ? AND criterion = ?",
            (tender_id, clean),
        )
        if item is None:
            raise NotFoundError(
                f"criterion {clean!r} does not exist on tender {tender_id}",
                code="checklist_item_not_found",
            )
        conn.execute(
            "UPDATE tender_checklist_items SET score = ?, notes = ?, scored_by = ?,"
            " scored_at = ? WHERE id = ?",
            (score, optional_text(notes, field="notes"), actor, db.now_iso(), item["id"]),
        )
        db.audit(
            conn,
            actor=actor,
            action="tender.checklist_score",
            entity_type="tender",
            entity_id=tender_id,
            detail={"criterion": clean, "score": score},
        )
        row = fetch_one(conn, "SELECT * FROM tender_checklist_items WHERE id = ?", (item["id"],))
        assert row is not None
        return row


def _transition(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    target: str,
    allowed_from: tuple[str, ...],
    submitted_on: date | None = None,
    decided_on: date | None = None,
    loss_reason: str | None = None,
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        tender = _tender_row(conn, tender_id)
        if tender["status"] not in allowed_from:
            raise StateError(
                f"tender {tender_id} is {tender['status']}; cannot become {target}",
                code="tender_transition_invalid",
            )
        if submitted_on is not None and submitted_on.isoformat() > str(tender["deadline_date"]):
            raise ValidationError(
                "submission date is after the tender deadline",
                code="tender_submitted_late",
            )
        if (
            decided_on is not None
            and tender["submitted_on"] is not None
            and decided_on.isoformat() < str(tender["submitted_on"])
        ):
            raise ValidationError(
                "decision date is before the submission date",
                code="tender_decided_before_submitted",
            )
        conn.execute(
            "UPDATE tenders SET status = ?,"
            " submitted_on = COALESCE(?, submitted_on),"
            " decided_on = COALESCE(?, decided_on),"
            " loss_reason = COALESCE(?, loss_reason),"
            " updated_by = ?, updated_at = ? WHERE id = ?",
            (
                target,
                submitted_on.isoformat() if submitted_on else None,
                decided_on.isoformat() if decided_on else None,
                loss_reason,
                actor,
                db.now_iso(),
                tender_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action=f"tender.{target}",
            entity_type="tender",
            entity_id=tender_id,
            detail={
                "submitted_on": submitted_on.isoformat() if submitted_on else None,
                "decided_on": decided_on.isoformat() if decided_on else None,
                "loss_reason": loss_reason,
            },
        )
        return _tender_row(conn, tender_id)


def submit_tender(db: Database, *, actor: str, tender_id: int, submitted_on: date) -> Row:
    return _transition(
        db,
        actor=actor,
        tender_id=tender_id,
        target="submitted",
        allowed_from=("draft",),
        submitted_on=submitted_on,
    )


def decide_tender(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    outcome: str,
    decided_on: date,
    loss_reason: str | None = None,
) -> Row:
    require_choice(outcome, ("won", "lost"), field="tender outcome")
    clean_reason = None
    if outcome == "lost":
        clean_reason = require_text(loss_reason or "", field="loss reason")
    elif loss_reason is not None:
        raise ValidationError(
            "a won tender has no loss reason", code="tender_loss_reason_unexpected"
        )
    return _transition(
        db,
        actor=actor,
        tender_id=tender_id,
        target=outcome,
        allowed_from=("submitted",),
        decided_on=decided_on,
        loss_reason=clean_reason,
    )


def withdraw_tender(db: Database, *, actor: str, tender_id: int) -> Row:
    return _transition(
        db,
        actor=actor,
        tender_id=tender_id,
        target="withdrawn",
        allowed_from=OPEN_STATUSES,
    )

"""Tender pipeline, deadline and win/loss reports.

Read-only analysis over the tender record: what is open and what it
is worth probability-weighted, what falls due soon, and how decided
tenders actually went -- including whether the win probabilities
recorded at the time were calibrated (average probability of won vs
lost). Nothing here mutates; the lifecycle lives in
:mod:`standfast.tenders`.
"""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ValidationError
from standfast.money import round_half_up
from standfast.store import Database, Row
from standfast.tenders import OPEN_STATUSES, TENDER_STATUSES, list_tenders


def pipeline_report(db: Database, *, as_of: date) -> Row:
    """Open tenders: gross and probability-weighted value, overdue."""
    rows = [row for row in list_tenders(db) if row["status"] in OPEN_STATUSES]
    by_status: dict[str, Row] = {}
    for status in OPEN_STATUSES:
        subset = [row for row in rows if row["status"] == status]
        by_status[status] = {
            "count": len(subset),
            "estimated_value_cents": sum(int(r["estimated_value_cents"]) for r in subset),
            "weighted_value_cents": sum(int(r["weighted_value_cents"]) for r in subset),
        }
    overdue = [row for row in rows if str(row["deadline_date"]) < as_of.isoformat()]
    return {
        "as_of": as_of.isoformat(),
        "open_count": len(rows),
        "estimated_value_cents": sum(int(r["estimated_value_cents"]) for r in rows),
        "weighted_value_cents": sum(int(r["weighted_value_cents"]) for r in rows),
        "by_status": by_status,
        "overdue_count": len(overdue),
        "overdue": overdue,
    }


def deadline_report(db: Database, *, as_of: date, within_days: int = 14) -> Row:
    """Open tenders due within the window (overdue included, flagged)."""
    if not 0 <= within_days <= 365:
        raise ValidationError(
            "within-days must be between 0 and 365", code="deadline_window_invalid"
        )
    horizon = as_of + timedelta(days=within_days)
    rows = []
    for row in list_tenders(db):
        if row["status"] not in OPEN_STATUSES:
            continue
        deadline = date.fromisoformat(str(row["deadline_date"]))
        if deadline > horizon:
            continue
        row["days_remaining"] = (deadline - as_of).days
        row["overdue"] = deadline < as_of
        rows.append(row)
    return {"as_of": as_of.isoformat(), "within_days": within_days, "tenders": rows}


def win_loss_report(db: Database) -> Row:
    """Decided tenders: win rate, values, calibration, loss reasons."""
    rows = list_tenders(db)
    by_status: dict[str, Row] = {}
    for status in TENDER_STATUSES:
        subset = [row for row in rows if row["status"] == status]
        by_status[status] = {
            "count": len(subset),
            "estimated_value_cents": sum(int(r["estimated_value_cents"]) for r in subset),
        }
    won = [row for row in rows if row["status"] == "won"]
    lost = [row for row in rows if row["status"] == "lost"]
    decided = len(won) + len(lost)

    def average_probability(subset: list[Row]) -> int | None:
        if not subset:
            return None
        total = sum(int(r["win_probability_bp"]) for r in subset)
        return round_half_up(Fraction(total, len(subset)))

    reasons: dict[str, int] = {}
    for row in lost:
        reason = str(row["loss_reason"])
        reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "by_status": by_status,
        "decided_count": decided,
        "win_rate_bp": None if decided == 0 else round_half_up(Fraction(len(won) * 10000, decided)),
        "won_value_cents": sum(int(r["estimated_value_cents"]) for r in won),
        "lost_value_cents": sum(int(r["estimated_value_cents"]) for r in lost),
        "average_probability_won_bp": average_probability(won),
        "average_probability_lost_bp": average_probability(lost),
        "loss_reasons": [
            {"reason": reason, "count": count}
            for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
    }

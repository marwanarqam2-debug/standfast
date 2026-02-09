"""Yard audit trend and summary reports.

Trend reads the frozen completion score, never a live recompute,
so a yard's history does not move when actions are verified
later. Averages are over scored audits only; an unscored audit
(all NA) is counted and excluded, never averaged as zero.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.money import basis_points, round_half_up
from standfast.store import Database, Row, fetch_all, fetch_one, status_counts
from standfast.yard_audits import AUDIT_STATUSES, ITEM_SELECT


def audit_trend(db: Database, *, yard_id: int | None = None) -> Row:
    """Completed-audit scores by yard and month, oldest first."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT a.yard_id, y.name AS yard_name, a.reference, a.completed_on,"
            " a.score_bp, substr(a.completed_on, 1, 7) AS month"
            " FROM yard_audits a JOIN yards y ON y.id = a.yard_id"
            " WHERE a.status = 'completed'"
            " AND (? IS NULL OR a.yard_id = ?)"
            " ORDER BY a.completed_on, a.id",
            (yard_id, yard_id),
        )
    by_yard: dict[int, list[Row]] = {}
    for row in rows:
        by_yard.setdefault(int(row["yard_id"]), []).append(row)
    yards: list[Row] = []
    for yard_rows in by_yard.values():
        scored = [int(row["score_bp"]) for row in yard_rows if row["score_bp"] is not None]
        months: dict[str, list[int]] = {}
        for row in yard_rows:
            if row["score_bp"] is not None:
                months.setdefault(str(row["month"]), []).append(int(row["score_bp"]))
        yards.append(
            {
                "yard_id": int(yard_rows[0]["yard_id"]),
                "yard_name": yard_rows[0]["yard_name"],
                "completed_audits": len(yard_rows),
                "scored_audits": len(scored),
                "unscored_audits": len(yard_rows) - len(scored),
                "latest_score_bp": yard_rows[-1]["score_bp"],
                "average_score_bp": (
                    round_half_up(Fraction(sum(scored), len(scored))) if scored else None
                ),
                "by_month": [
                    {
                        "month": month,
                        "audits": len(scores),
                        "average_score_bp": round_half_up(Fraction(sum(scores), len(scores))),
                    }
                    for month, scores in sorted(months.items())
                ],
                "audits": yard_rows,
            }
        )
    yards.sort(key=lambda yard: str(yard["yard_name"]))
    return {"yards": yards, "yard_count": len(yards)}


def audit_summary(db: Database, *, as_of: date | None = None) -> Row:
    """Live position: audits by status, hazards, actions, scores."""
    effective = as_of or date.today()
    with db.read() as conn:
        by_status = status_counts(conn, "yard_audits", AUDIT_STATUSES)
        items = fetch_all(
            conn,
            "SELECT outcome, severity, COUNT(*) AS n FROM yard_audit_items"
            " GROUP BY outcome, severity",
        )
        scores = fetch_all(
            conn,
            "SELECT score_bp FROM yard_audits WHERE status = 'completed' AND score_bp IS NOT NULL",
        )
    by_outcome = {outcome: 0 for outcome in ("pending", "pass", "fail", "na")}
    fails_by_severity = {severity: 0 for severity in ("observation", "minor", "major", "critical")}
    for row in items:
        by_outcome[str(row["outcome"])] += int(row["n"])
        if row["outcome"] == "fail":
            fails_by_severity[str(row["severity"])] += int(row["n"])
    actions = open_actions(db, as_of=effective)
    answered = by_outcome["pass"] + by_outcome["fail"]
    return {
        "as_of": effective.isoformat(),
        "audits_by_status": by_status,
        "items_by_outcome": by_outcome,
        "fails_by_severity": fails_by_severity,
        "pass_rate_bp": basis_points(by_outcome["pass"], answered),
        "average_score_bp": (
            round_half_up(Fraction(sum(int(row["score_bp"]) for row in scores), len(scores)))
            if scores
            else None
        ),
        "open_actions": actions,
        "open_action_count": len(actions),
        "overdue_action_count": sum(1 for row in actions if row["overdue"]),
    }


def open_actions(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Unverified actions oldest due first, with overdue flagged."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            ITEM_SELECT + " WHERE i.action_status IN ('open', 'completed')"
            " ORDER BY i.action_due_on, i.id",
        )
    for row in rows:
        due = date.fromisoformat(str(row["action_due_on"]))
        row["days_overdue"] = max(0, (effective - due).days)
        row["overdue"] = due < effective
    return rows


def overdue_action_count(conn: sqlite3.Connection, *, as_of: date) -> int:
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM yard_audit_items"
        " WHERE action_status IN ('open', 'completed') AND action_due_on < ?",
        (as_of.isoformat(),),
    )
    return int(row["n"]) if row else 0

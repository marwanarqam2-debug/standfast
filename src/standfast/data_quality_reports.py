"""Data-quality reports over stored runs.

Trend compares stored runs, never a recomputation, so a fix
shows up as a drop between the run before and the run after.
Persistent violations are entities flagged in every one of the
most recent runs -- the list that needs a decision, not another
reminder. With no runs yet, reports say so with nulls rather
than inventing a clean bill of health.
"""

from __future__ import annotations

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one


def data_quality_summary(db: Database) -> Row:
    with db.read() as conn:
        rules = fetch_one(
            conn,
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(enabled = 1), 0) AS enabled FROM data_quality_rules",
        )
        latest = fetch_one(
            conn, "SELECT * FROM data_quality_runs ORDER BY run_on DESC, id DESC LIMIT 1"
        )
        by_rule: list[Row] = []
        if latest is not None:
            by_rule = fetch_all(
                conn,
                "SELECT r.code AS rule_code, r.severity, COUNT(*) AS violations"
                " FROM data_quality_violations v"
                " JOIN data_quality_rules r ON r.id = v.rule_id"
                " WHERE v.run_id = ? GROUP BY r.code, r.severity"
                " ORDER BY violations DESC, r.code",
                (int(latest["id"]),),
            )
    assert rules is not None
    return {
        "rules_total": int(rules["total"]),
        "rules_enabled": int(rules["enabled"]),
        "latest_run": latest,
        "latest_violations_by_rule": by_rule,
    }


def data_quality_trend(db: Database, *, limit: int = 12) -> list[Row]:
    if limit < 1:
        raise ValidationError(f"limit must be positive: {limit}", code="limit_invalid")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM data_quality_runs ORDER BY run_on DESC, id DESC LIMIT ?",
            (limit,),
        )
    rows.reverse()
    previous: int | None = None
    for row in rows:
        count = int(row["violation_count"])
        row["violation_delta"] = None if previous is None else count - previous
        previous = count
    return rows


def persistent_violations(db: Database, *, runs: int = 3) -> Row:
    """Entities flagged in every one of the most recent ``runs`` runs."""
    if runs < 1:
        raise ValidationError(f"runs must be positive: {runs}", code="runs_invalid")
    with db.read() as conn:
        recent = fetch_all(
            conn,
            "SELECT id, reference, run_on FROM data_quality_runs"
            " ORDER BY run_on DESC, id DESC LIMIT ?",
            (runs,),
        )
        if len(recent) < runs:
            return {
                "runs_considered": len(recent),
                "runs_requested": runs,
                "persistent": [],
                "note": "not enough runs yet to call a violation persistent",
            }
        run_ids = [int(r["id"]) for r in recent]
        marks = ", ".join("?" for _ in run_ids)
        rows = fetch_all(
            conn,
            "SELECT v.entity_kind, v.entity_id,"  # noqa: S608
            " MAX(v.entity_reference) AS entity_reference,"
            " COUNT(DISTINCT v.run_id) AS runs_flagged,"
            " GROUP_CONCAT(DISTINCT r.code) AS rule_codes"
            " FROM data_quality_violations v"
            " JOIN data_quality_rules r ON r.id = v.rule_id"
            f" WHERE v.run_id IN ({marks})"
            " GROUP BY v.entity_kind, v.entity_id"
            " HAVING COUNT(DISTINCT v.run_id) = ?"
            " ORDER BY v.entity_kind, v.entity_id",
            (*run_ids, runs),
        )
    return {
        "runs_considered": runs,
        "runs_requested": runs,
        "run_references": [r["reference"] for r in recent],
        "persistent": rows,
    }

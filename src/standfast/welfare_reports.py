"""Welfare summary: open bands, overdue actions, unchecked crew."""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all, status_counts
from standfast.welfare import WELFARE_STATUSES


def welfare_summary(db: Database, *, as_of: date | None = None) -> Row:
    when = as_of or date.today()
    with db.read() as conn:
        counts = status_counts(conn, "welfare_checks", WELFARE_STATUSES)
        bands = {"ok": 0, "watch": 0, "high": 0}
        for band_row in fetch_all(
            conn,
            "SELECT fatigue_band AS band, COUNT(*) AS n FROM welfare_checks GROUP BY fatigue_band",
        ):
            bands[str(band_row["band"])] = int(band_row["n"])
        open_high = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM welfare_checks"
            " WHERE status = 'open' AND fatigue_band = 'high'",
        )[0]["n"]
        overdue_actions = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM welfare_actions WHERE status = 'open' AND due_on < ?",
            (when.isoformat(),),
        )[0]["n"]
        near_miss_open = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM near_miss_log WHERE status = 'open'"
            " AND severity IN ('high', 'critical')",
        )[0]["n"]
        unchecked = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM crew_members m WHERE m.active = 1"
            " AND NOT EXISTS (SELECT 1 FROM welfare_checks w"
            "   WHERE w.member_id = m.id AND w.checked_on >= date(?, '-90 days'))",
            (when.isoformat(),),
        )[0]["n"]
    return {
        "as_of": when.isoformat(),
        "checks": counts,
        "bands": bands,
        "open_high_band": int(open_high),
        "overdue_actions": int(overdue_actions),
        "open_serious_near_misses": int(near_miss_open),
        "members_unchecked_90_days": int(unchecked),
    }

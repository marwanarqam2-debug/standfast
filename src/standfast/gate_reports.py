"""Gate reports: overstays and movement summary.

An overstay is a movement still open past the threshold
(``environment.gate_overstay_hours``, default 12) at the moment of
asking, or a closed movement whose dwell exceeded it. Dwell is
whole minutes between entry and exit (or now, for open movements).
"""

from __future__ import annotations

from datetime import datetime

from standfast.dates import format_datetime, parse_datetime
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all


def _dwell_minutes(entered_at: str, exited_at: str | None, *, as_of: datetime) -> int:
    start = parse_datetime(entered_at)
    end = parse_datetime(exited_at) if exited_at else as_of
    return int((end - start).total_seconds() // 60)


def overstay_report(
    db: Database, *, as_of: datetime, threshold_hours: int | None = None
) -> list[Row]:
    threshold = (
        int(setting_value(db, "environment.gate_overstay_hours"))
        if threshold_hours is None
        else threshold_hours
    )
    with db.read() as conn:
        movements = fetch_all(
            conn,
            "SELECT g.*, y.name AS yard_name FROM gate_movements g"
            " JOIN yards y ON y.id = g.yard_id"
            " WHERE g.entered_at <= ? ORDER BY g.entered_at, g.id",
            (format_datetime(as_of),),
        )
    rows: list[Row] = []
    for movement in movements:
        dwell = _dwell_minutes(
            str(movement["entered_at"]),
            str(movement["exited_at"]) if movement["exited_at"] else None,
            as_of=as_of,
        )
        if dwell > threshold * 60:
            rows.append(
                {
                    **movement,
                    "dwell_minutes": dwell,
                    "still_on_site": movement["exited_at"] is None,
                    "threshold_hours": threshold,
                }
            )
    rows.sort(key=lambda row: -int(row["dwell_minutes"]))
    return rows


def gate_summary(
    db: Database, *, from_at: datetime | None = None, to_at: datetime | None = None
) -> Row:
    start = format_datetime(from_at) if from_at else None
    end = format_datetime(to_at) if to_at else None
    with db.read() as conn:
        movements = fetch_all(
            conn,
            "SELECT * FROM gate_movements"
            " WHERE (? IS NULL OR entered_at >= ?) AND (? IS NULL OR entered_at <= ?)"
            " ORDER BY entered_at, id",
            (start, start, end, end),
        )
    by_kind: dict[str, int] = {}
    by_purpose: dict[str, int] = {}
    dwell_total = 0
    closed = 0
    for movement in movements:
        by_kind[str(movement["kind"])] = by_kind.get(str(movement["kind"]), 0) + 1
        by_purpose[str(movement["purpose"])] = by_purpose.get(str(movement["purpose"]), 0) + 1
        if movement["exited_at"]:
            closed += 1
            dwell_total += _dwell_minutes(
                str(movement["entered_at"]),
                str(movement["exited_at"]),
                as_of=parse_datetime(str(movement["exited_at"])),
            )
    return {
        "from_at": start,
        "to_at": end,
        "movements": len(movements),
        "by_kind": by_kind,
        "by_purpose": by_purpose,
        "still_on_site": len(movements) - closed,
        "average_dwell_minutes": (dwell_total // closed) if closed else None,
    }

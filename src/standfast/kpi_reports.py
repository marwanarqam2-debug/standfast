"""KPI trend, thresholds and alerts.

Thresholds are operator guardrails: a floor (utilisation must not
fall below), a ceiling (overdue balance must not rise above), or
both. Alerts compare a snapshot against them and carry exit code
1 on any breach, so a cron job can page on it. A KPI whose value
is ``None`` (zero denominator) against a set threshold is itself
an alert -- the guardrail cannot be checked, which is exactly
when a human should look.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.errors import NotFoundError, ValidationError
from standfast.kpi import KPI_KEYS, get_snapshot, kpi_definition
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_date_range


def set_threshold(
    db: Database,
    *,
    actor: str,
    kpi_key: str,
    min_value: int | None = None,
    max_value: int | None = None,
) -> Row:
    actor = require_actor(actor)
    definition = kpi_definition(kpi_key)
    if min_value is None and max_value is None:
        raise ValidationError(
            "a threshold needs a minimum, a maximum, or both", code="kpi_threshold_empty"
        )
    if min_value is not None and max_value is not None and min_value > max_value:
        raise ValidationError(
            f"minimum {min_value} is above maximum {max_value}",
            code="kpi_threshold_inverted",
        )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kpi_thresholds (kpi_key, min_value, max_value, updated_by, updated_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (kpi_key) DO UPDATE SET min_value = excluded.min_value,"
            " max_value = excluded.max_value, updated_by = excluded.updated_by,"
            " updated_at = excluded.updated_at",
            (definition.key, min_value, max_value, actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="kpi.threshold_set",
            entity_type="kpi_threshold",
            entity_id=None,
            detail={"kpi_key": definition.key, "min_value": min_value, "max_value": max_value},
        )
        row = fetch_one(conn, "SELECT * FROM kpi_thresholds WHERE kpi_key = ?", (definition.key,))
    assert row is not None
    row["unit"] = definition.unit
    return row


def clear_threshold(db: Database, *, actor: str, kpi_key: str) -> Row:
    actor = require_actor(actor)
    definition = kpi_definition(kpi_key)
    with db.transaction() as conn:
        cursor = conn.execute("DELETE FROM kpi_thresholds WHERE kpi_key = ?", (definition.key,))
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"no threshold set for KPI {definition.key}", code="kpi_threshold_missing"
            )
        db.audit(
            conn,
            actor=actor,
            action="kpi.threshold_clear",
            entity_type="kpi_threshold",
            entity_id=None,
            detail={"kpi_key": definition.key},
        )
    return {"kpi_key": definition.key, "cleared": True}


def list_thresholds(db: Database) -> list[Row]:
    with db.read() as conn:
        rows = fetch_all(conn, "SELECT * FROM kpi_thresholds ORDER BY kpi_key")
    for row in rows:
        row["unit"] = kpi_definition(str(row["kpi_key"])).unit
    return rows


def kpi_alerts(db: Database, *, as_of: date | None = None) -> Row:
    """Threshold breaches in one snapshot (latest by default)."""
    snapshot = get_snapshot(db, as_of=as_of)
    thresholds = {str(row["kpi_key"]): row for row in list_thresholds(db)}
    alerts: list[Row] = []
    checked = 0
    for key in KPI_KEYS:
        threshold = thresholds.get(key)
        if threshold is None:
            continue
        checked += 1
        value_row = snapshot["values"].get(key)
        value = value_row["value"] if value_row else None
        breach: str | None = None
        if value is None:
            breach = "no_value"
        elif threshold["min_value"] is not None and value < int(threshold["min_value"]):
            breach = "below_min"
        elif threshold["max_value"] is not None and value > int(threshold["max_value"]):
            breach = "above_max"
        if breach is not None:
            alerts.append(
                {
                    "kpi_key": key,
                    "unit": threshold["unit"],
                    "value": value,
                    "min_value": threshold["min_value"],
                    "max_value": threshold["max_value"],
                    "breach": breach,
                }
            )
    return {
        "as_of": snapshot["as_of"],
        "thresholds_checked": checked,
        "alerts": alerts,
        "exit_code": 1 if alerts else 0,
    }


def kpi_trend(
    db: Database,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    keys: list[str] | None = None,
) -> Row:
    """Per-KPI series over captured snapshots with first/last/delta."""
    if from_date is not None and to_date is not None:
        require_date_range(from_date, to_date, start_field="from", end_field="to")
    selected = [kpi_definition(key).key for key in keys] if keys else list(KPI_KEYS)
    placeholders = ", ".join("?" for _ in selected)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            f"SELECT s.as_of, v.kpi_key, v.value, v.unit FROM kpi_snapshots s"  # noqa: S608
            f" JOIN kpi_snapshot_values v ON v.snapshot_id = s.id"
            f" WHERE v.kpi_key IN ({placeholders})"
            " AND (? IS NULL OR s.as_of >= ?) AND (? IS NULL OR s.as_of <= ?)"
            " ORDER BY s.as_of",
            (
                *selected,
                from_date.isoformat() if from_date else None,
                from_date.isoformat() if from_date else None,
                to_date.isoformat() if to_date else None,
                to_date.isoformat() if to_date else None,
            ),
        )
    series: dict[str, list[Row]] = {key: [] for key in selected}
    units: dict[str, str] = {}
    for row in rows:
        series[str(row["kpi_key"])].append({"as_of": row["as_of"], "value": row["value"]})
        units[str(row["kpi_key"])] = str(row["unit"])
    trends: list[Row] = []
    for key in selected:
        points = series[key]
        present = [point for point in points if point["value"] is not None]
        first = present[0] if present else None
        last = present[-1] if present else None
        delta: int | None = None
        delta_bp: int | None = None
        if first is not None and last is not None:
            delta = int(last["value"]) - int(first["value"])
            if int(first["value"]) != 0:
                delta_bp = round_half_up(Fraction(delta * 10000, abs(int(first["value"]))))
        trends.append(
            {
                "kpi_key": key,
                "unit": units.get(key, kpi_definition(key).unit),
                "points": points,
                "first": first,
                "last": last,
                "delta": delta,
                "delta_bp": delta_bp,
                "min_value": min((int(p["value"]) for p in present), default=None),
                "max_value": max((int(p["value"]) for p in present), default=None),
            }
        )
    return {
        "from": from_date.isoformat() if from_date else None,
        "to": to_date.isoformat() if to_date else None,
        "snapshot_days": len({str(row["as_of"]) for row in rows}),
        "trends": trends,
    }

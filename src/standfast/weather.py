"""Weather planning: manual observations and forecasts, risk flags.

Standfast has no weather feed and does not pretend to: every
record is entered by a named person, from whatever source they
trust, and the source text is kept with it. What the system adds
is judgement against configured thresholds -- sustained wind,
gusts and rain limits from settings -- applied the same way to
every scheduled job, so "too windy to erect" is a stated rule
with numbers, not a feeling. A site-specific record beats the
general record for that date; where neither exists the risk is
``unknown``, never assumed safe.

Postponement suggestions look for the first later date with an
active forecast inside the thresholds. A date with no forecast
is not suggested: unknown weather is not good weather.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import NotFoundError, ValidationError
from standfast.references import assign_reference
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_one, filtered_rows, require_row
from standfast.validate import optional_text, require_actor, require_choice, require_text

WEATHER_KINDS = ("observation", "forecast")
WEATHER_CONDITIONS = ("clear", "cloud", "rain", "snow", "fog", "frost", "heat", "storm")
WEATHER_STATUSES = ("active", "superseded")
# Job kinds that put people at height or move loads; inspect and
# repair stay possible in worse weather, so they are flagged at
# the same thresholds but reported separately from erect work.
HEIGHT_KINDS = ("erect", "dismantle", "deliver", "collect")


def thresholds(db: Database) -> Row:
    """The configured weather limits, stated with every judgement."""
    return {
        "wind_limit_kmh": int(setting_value(db, "weather.wind_limit_kmh")),
        "gust_limit_kmh": int(setting_value(db, "weather.gust_limit_kmh")),
        "rain_limit_mm": int(setting_value(db, "weather.rain_limit_mm")),
    }


def breaches(row: Row, limits: Row) -> list[str]:
    """Which thresholds a record meets or exceeds, named exactly."""
    found: list[str] = []
    if int(row["wind_kmh"]) >= int(limits["wind_limit_kmh"]):
        found.append(f"wind {row['wind_kmh']} km/h >= limit {limits['wind_limit_kmh']}")
    if int(row["gust_kmh"]) >= int(limits["gust_limit_kmh"]):
        found.append(f"gusts {row['gust_kmh']} km/h >= limit {limits['gust_limit_kmh']}")
    if int(row["rain_mm"]) >= int(limits["rain_limit_mm"]) and int(limits["rain_limit_mm"]) > 0:
        found.append(f"rain {row['rain_mm']} mm >= limit {limits['rain_limit_mm']}")
    if row["condition"] == "storm":
        found.append("condition storm")
    return found


def _decorate(row: Row, limits: Row) -> Row:
    row["breaches"] = breaches(row, limits)
    row["at_risk"] = bool(row["breaches"])
    return row


_SELECT = (
    "SELECT w.*, s.name AS site_name FROM weather_records w LEFT JOIN sites s ON s.id = w.site_id"
)


def _weather_row(conn: sqlite3.Connection, weather_id: int) -> Row:
    return require_row(
        conn,
        _SELECT + " WHERE w.id = ?",
        (weather_id,),
        f"weather record {weather_id} does not exist",
        code="weather_record_not_found",
    )


def record_weather(
    db: Database,
    *,
    actor: str,
    kind: str,
    valid_date: date,
    condition: str,
    wind_kmh: int,
    gust_kmh: int,
    rain_mm: int = 0,
    temperature_c: int | None = None,
    site_id: int | None = None,
    source: str = "manual",
    notes: str | None = None,
) -> Row:
    """Record one observation or forecast, superseding the active one.

    The superseded record stays: what was expected yesterday, and
    that it changed, is planning history.
    """
    actor = require_actor(actor)
    clean_kind = require_choice(kind, WEATHER_KINDS, field="weather kind")
    clean_condition = require_choice(condition, WEATHER_CONDITIONS, field="weather condition")
    for value, field, high in (
        (wind_kmh, "wind km/h", 300),
        (gust_kmh, "gust km/h", 400),
        (rain_mm, "rain mm", 500),
    ):
        if isinstance(value, bool) or not 0 <= value <= high:
            raise ValidationError(
                f"{field} must be between 0 and {high}, not {value}",
                code="weather_value_invalid",
            )
    if gust_kmh < wind_kmh:
        raise ValidationError(
            f"gusts {gust_kmh} km/h cannot be below sustained wind {wind_kmh} km/h",
            code="weather_gust_below_wind",
        )
    if temperature_c is not None and not -50 <= temperature_c <= 60:
        raise ValidationError(
            f"temperature must be between -50 and 60 C, not {temperature_c}",
            code="weather_value_invalid",
        )
    clean_source = require_text(source, field="weather source", max_length=100)
    limits = thresholds(db)
    with db.transaction() as conn:
        if site_id is not None:
            site = fetch_one(conn, "SELECT id FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
        superseded = conn.execute(
            "UPDATE weather_records SET status = 'superseded'"
            " WHERE kind = ? AND valid_date = ? AND status = 'active'"
            " AND ((site_id IS NULL AND ? IS NULL) OR site_id = ?)",
            (clean_kind, valid_date.isoformat(), site_id, site_id),
        ).rowcount
        cursor = conn.execute(
            "INSERT INTO weather_records (reference, kind, site_id, valid_date,"
            " condition, wind_kmh, gust_kmh, rain_mm, temperature_c, source,"
            " notes, recorded_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                site_id,
                valid_date.isoformat(),
                clean_condition,
                wind_kmh,
                gust_kmh,
                rain_mm,
                temperature_c,
                clean_source,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        weather_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "weather_records", weather_id, "WX")
        db.audit(
            conn,
            actor,
            "weather.record",
            "weather_record",
            weather_id,
            {
                "reference": reference,
                "kind": clean_kind,
                "valid_date": valid_date.isoformat(),
                "site_id": site_id,
                "condition": clean_condition,
                "wind_kmh": wind_kmh,
                "gust_kmh": gust_kmh,
                "rain_mm": rain_mm,
                "superseded": superseded,
            },
        )
        return _decorate(_weather_row(conn, weather_id), limits)


def get_weather(db: Database, weather_id: int) -> Row:
    limits = thresholds(db)
    with db.read() as conn:
        return _decorate(_weather_row(conn, weather_id), limits)


def list_weather(
    db: Database,
    *,
    kind: str | None = None,
    status: str | None = None,
    site_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Row]:
    if kind is not None:
        require_choice(kind, WEATHER_KINDS, field="weather kind")
    if status is not None:
        require_choice(status, WEATHER_STATUSES, field="weather status")
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError("date range ends before it starts", code="weather_range_invalid")
    limits = thresholds(db)
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "w.kind = ?": kind,
            "w.status = ?": status,
            "w.site_id = ?": site_id,
            "w.valid_date >= ?": date_from.isoformat() if date_from else None,
            "w.valid_date <= ?": date_to.isoformat() if date_to else None,
        },
        suffix=" ORDER BY w.valid_date, w.kind, w.id",
    )
    return [_decorate(row, limits) for row in rows]


def active_weather_record(
    conn: sqlite3.Connection, *, kind: str, on_date: date, site_id: int | None
) -> Row | None:
    """Site record beats general; neither means unknown, not safe."""
    if site_id is not None:
        row = fetch_one(
            conn,
            _SELECT + " WHERE w.kind = ? AND w.valid_date = ? AND w.site_id = ?"
            " AND w.status = 'active'",
            (kind, on_date.isoformat(), site_id),
        )
        if row is not None:
            return row
    return fetch_one(
        conn,
        _SELECT + " WHERE w.kind = ? AND w.valid_date = ? AND w.site_id IS NULL"
        " AND w.status = 'active'",
        (kind, on_date.isoformat()),
    )


def weather_for_date(
    db: Database, *, on_date: date, site_id: int | None = None, kind: str = "forecast"
) -> Row:
    """The applicable record for a date, or an explicit unknown."""
    require_choice(kind, WEATHER_KINDS, field="weather kind")
    limits = thresholds(db)
    with db.read() as conn:
        row = active_weather_record(conn, kind=kind, on_date=on_date, site_id=site_id)
    if row is None:
        return {
            "valid_date": on_date.isoformat(),
            "kind": kind,
            "site_id": site_id,
            "known": False,
            "at_risk": None,
            "breaches": [],
            "thresholds": limits,
            "record": None,
            "exit_code": 1,
        }
    decorated = _decorate(row, limits)
    return {
        "valid_date": on_date.isoformat(),
        "kind": kind,
        "site_id": site_id,
        "known": True,
        "at_risk": decorated["at_risk"],
        "breaches": decorated["breaches"],
        "thresholds": limits,
        "record": decorated,
        "exit_code": 1 if decorated["at_risk"] else 0,
    }

"""Typed settings: company profile and operator defaults.

The registry below is the contract: every key, its type, its default
and its validation. The ``settings`` table (migration 10) stores only
overrides as text; reads parse and re-validate, so a hand-edited row
fails loudly instead of silently changing a tax rate. Setting a
value is a mutation: actor required, audit row written, old and new
values recorded.

Defaults are only ever *defaults*: invoices, quotes, purchase orders
and deliveries snapshot the tax rate / terms / tariff they were
created with, so changing a setting never reprices history.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from standfast.errors import DatabaseError, NotFoundError, ValidationError
from standfast.money import parse_money
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.transport_charges import (
    DEFAULT_BASE_CENTS,
    DEFAULT_PER_KM_CENTS,
    DEFAULT_WAITING_BLOCK_CENTS,
    Tariff,
)
from standfast.validate import (
    clean_email,
    optional_text,
    require_actor,
    require_payment_terms_days,
    require_tax_rate_basis_points,
    require_text,
)


@dataclass(frozen=True)
class Setting:
    key: str
    kind: str  # "text" | "int" | "cents" | "email"
    default: Any
    description: str
    # Inclusive bounds for int/cents settings; None means unbounded above.
    bounds: tuple[int, int | None] = (0, None)


def _text(key: str, default: str, description: str) -> Setting:
    return Setting(key, "text", default, description)


def _int(
    key: str, default: int, description: str, bounds: tuple[int, int | None] = (0, None)
) -> Setting:
    return Setting(key, "int", default, description, bounds)


def _cents(key: str, default: int, description: str) -> Setting:
    return Setting(key, "cents", default, description)


SETTINGS: tuple[Setting, ...] = (
    _text("company.name", "Standfast", "company name printed on documents"),
    _text("company.address", "", "company address printed on documents"),
    _text("company.tax_id", "", "tax/VAT registration printed on documents"),
    Setting("company.email", "email", "", "company contact email on documents"),
    _text("company.phone", "", "company contact phone on documents"),
    _text("company.currency_code", "", "currency code shown beside amounts"),
    _text("documents.footer", "", "footer text printed on every document"),
    _int(
        "defaults.tax_rate_basis_points",
        0,
        "default tax rate for new invoices/quotes/orders (2000 = 20%)",
    ),
    _int("defaults.payment_terms_days", 30, "default payment terms for new customers/suppliers"),
    _cents(
        "defaults.transport_base_cents",
        DEFAULT_BASE_CENTS,
        "default flat transport charge per trip",
    ),
    _cents(
        "defaults.transport_per_km_cents",
        DEFAULT_PER_KM_CENTS,
        "default transport charge per kilometre",
    ),
    _cents(
        "defaults.transport_waiting_block_cents",
        DEFAULT_WAITING_BLOCK_CENTS,
        "default charge per started 15 minutes of waiting beyond 30 included",
    ),
    _int(
        "labour.overtime_threshold_minutes",
        480,
        "worked minutes per day before overtime classification",
        (60, 720),
    ),
    _int(
        "labour.daily_cap_minutes", 960, "maximum recorded minutes per member per day", (480, 1440)
    ),
    _int(
        "labour.weekly_cap_minutes",
        3600,
        "maximum recorded minutes per member per week",
        (480, 10080),
    ),
    _int(
        "dispatch.average_speed_kmh",
        40,
        "assumed average road speed for route arrival estimates",
        (5, 120),
    ),
    _int(
        "dispatch.stop_service_minutes",
        30,
        "minutes allowed at each delivery stop on a route",
        (0, 480),
    ),
    _int(
        "dispatch.daily_driving_cap_minutes",
        540,
        "maximum driving plus service minutes per driver per day",
        (60, 1440),
    ),
    _int(
        "sites.require_inductions",
        0,
        "1 refuses scheduling a crew whose members lack a site induction",
        (0, 1),
    ),
    _int(
        "credit.block_poor_score",
        0,
        "1 refuses reserving hires for customers in the poor credit band",
        (0, 1),
    ),
    _int(
        "credit.watch_score",
        600,
        "scores below this put a customer on the credit watchlist",
        (0, 1000),
    ),
    _int(
        "environment.diesel_co2_grams_per_litre",
        2680,
        "estimated CO2e grams per litre of diesel burned (carbon report)",
        (0, 10000),
    ),
    _int(
        "environment.gate_overstay_hours",
        12,
        "hours on site before a gate movement counts as an overstay",
        (1, 168),
    ),
    _int(
        "training.warning_days",
        90,
        "days before card expiry the training matrix flags expiring",
        (0, 365),
    ),
    _int(
        "tags.amber_due_within_days",
        2,
        "inspection due within this many days makes a scaffold tag amber",
        (0, 7),
    ),
    _int(
        "weather.wind_limit_kmh",
        50,
        "sustained wind at or above this flags scheduled work at risk",
        (1, 200),
    ),
    _int(
        "weather.gust_limit_kmh",
        65,
        "gusts at or above this flag scheduled work at risk",
        (1, 250),
    ),
    _int(
        "weather.rain_limit_mm",
        10,
        "rain at or above this many mm flags scheduled work at risk",
        (0, 200),
    ),
    _int(
        "webhooks.default_max_attempts",
        5,
        "delivery attempts before a webhook event dead-letters",
        (1, 10),
    ),
    _cents(
        "approvals.po_threshold_cents",
        0,
        "purchase orders at or above this total need an approved chain"
        " before sending (0 disables the gate)",
    ),
    _int(
        "roster.max_consecutive_days",
        6,
        "most rostered work days in a row before a rest day is required",
        (1, 14),
    ),
    _int(
        "lifecycle.due_within_days",
        365,
        "component lines within this many days of end of expected life"
        " count as due for replacement planning",
        (0, 3650),
    ),
    _int(
        "welfare.watch_weekly_minutes",
        2880,
        "average worked minutes per week at or above this flags a welfare watch",
        (60, 10080),
    ),
    _int(
        "welfare.high_weekly_minutes",
        3600,
        "average worked minutes per week at or above this flags high fatigue",
        (60, 10080),
    ),
    _int(
        "welfare.max_streak_days",
        6,
        "consecutive worked days beyond this flag a welfare watch",
        (1, 31),
    ),
    _int(
        "roster.min_rest_days_per_week",
        1,
        "rest days required in any rolling seven rostered days",
        (0, 3),
    ),
)

_BY_KEY = {setting.key: setting for setting in SETTINGS}


def _definition(key: str) -> Setting:
    cleaned = key.strip().lower()
    if cleaned not in _BY_KEY:
        raise NotFoundError(
            f"unknown setting {key!r}; known keys: {', '.join(sorted(_BY_KEY))}",
            code="setting_unknown",
        )
    return _BY_KEY[cleaned]


def _validate(setting: Setting, value: Any) -> Any:
    """Coerce and validate a typed value for ``setting``."""
    if setting.kind == "text":
        if not isinstance(value, str):
            raise ValidationError(f"{setting.key} must be text", code="setting_type_invalid")
        if setting.key == "company.name":
            return require_text(value, field="company name", max_length=200)
        if setting.key == "company.currency_code":
            cleaned = optional_text(value, field="currency code", max_length=8) or ""
            if cleaned and not cleaned.isalpha():
                raise ValidationError(
                    "currency code must be letters, e.g. GBP", code="setting_value_invalid"
                )
            return cleaned.upper()
        return optional_text(value, field=setting.key, max_length=1000) or ""
    if setting.kind == "email":
        if not isinstance(value, str):
            raise ValidationError(f"{setting.key} must be text", code="setting_type_invalid")
        return clean_email(value) or ""
    # int / cents
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{setting.key} must be a whole number", code="setting_type_invalid")
    if setting.key == "defaults.tax_rate_basis_points":
        return require_tax_rate_basis_points(value)
    if setting.key == "defaults.payment_terms_days":
        return require_payment_terms_days(value)
    bounds = setting.bounds
    if value < bounds[0] or (bounds[1] is not None and value > bounds[1]):
        raise ValidationError(
            f"{setting.key} must be between {bounds[0]} and {bounds[1]}, not {value}",
            code="setting_value_invalid",
        )
    return value


def _parse_stored(setting: Setting, raw: str) -> Any:
    if setting.kind in ("int", "cents"):
        try:
            value: Any = int(raw)
        except ValueError:
            raise DatabaseError(
                f"stored setting {setting.key} is not a whole number: {raw!r}",
                code="setting_stored_invalid",
            ) from None
    else:
        value = raw
    try:
        return _validate(setting, value)
    except ValidationError as exc:
        raise DatabaseError(
            f"stored setting {setting.key} is invalid: {exc.message}",
            code="setting_stored_invalid",
        ) from exc


def _stored(conn: sqlite3.Connection) -> dict[str, Row]:
    return {str(row["key"]): row for row in fetch_all(conn, "SELECT * FROM settings")}


def _row(setting: Setting, stored: Row | None) -> Row:
    return {
        "key": setting.key,
        "kind": setting.kind,
        "value": _parse_stored(setting, str(stored["value"]))
        if stored is not None
        else setting.default,
        "default": setting.default,
        "source": "stored" if stored is not None else "default",
        "description": setting.description,
        "updated_by": stored["updated_by"] if stored is not None else None,
        "updated_at": stored["updated_at"] if stored is not None else None,
    }


def get_setting(db: Database, key: str) -> Row:
    """One setting with its effective value and where it came from."""
    setting = _definition(key)
    with db.read() as conn:
        row = fetch_one(conn, "SELECT * FROM settings WHERE key = ?", (setting.key,))
    return _row(setting, row)


def list_settings(db: Database) -> list[Row]:
    """Every setting, effective values, in registry order."""
    with db.read() as conn:
        stored = _stored(conn)
    rows = [_row(setting, stored.get(setting.key)) for setting in SETTINGS]
    unknown = sorted(set(stored) - set(_BY_KEY))
    if unknown:
        raise DatabaseError(
            f"stored settings not in the registry: {', '.join(unknown)}",
            code="setting_stored_invalid",
        )
    return rows


def parse_setting_input(key: str, text: str) -> Any:
    """Parse CLI text for a setting: money for cents, int for int."""
    setting = _definition(key)
    if setting.kind == "cents":
        return parse_money(text, field=setting.key)
    if setting.kind == "int":
        try:
            return int(text.strip())
        except ValueError:
            raise ValidationError(
                f"{setting.key} must be a whole number: {text!r}",
                code="setting_type_invalid",
            ) from None
    return text


def set_setting(db: Database, *, actor: str, key: str, value: Any) -> Row:
    """Store an override, audited with old and new values."""
    actor = require_actor(actor)
    setting = _definition(key)
    cleaned = _validate(setting, value)
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT * FROM settings WHERE key = ?", (setting.key,))
        old = _parse_stored(setting, str(existing["value"])) if existing else setting.default
        conn.execute(
            "INSERT INTO settings (key, value, updated_by, updated_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_by = excluded.updated_by, updated_at = excluded.updated_at",
            (setting.key, str(cleaned), actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor,
            "setting.set",
            "setting",
            None,
            {"key": setting.key, "old_value": old, "new_value": cleaned},
        )
    return get_setting(db, setting.key)


def setting_value(db: Database, key: str) -> Any:
    """The effective typed value of one setting."""
    return get_setting(db, key)["value"]


def company_profile(db: Database) -> Row:
    """The company identity printed on documents."""
    values = {row["key"]: row["value"] for row in list_settings(db)}
    return {
        "name": values["company.name"],
        "address": values["company.address"],
        "tax_id": values["company.tax_id"],
        "email": values["company.email"],
        "phone": values["company.phone"],
        "currency_code": values["company.currency_code"],
        "footer": values["documents.footer"],
    }


def default_tax_rate_basis_points(db: Database) -> int:
    """Tax rate applied to new invoices/quotes/orders when unspecified."""
    return int(setting_value(db, "defaults.tax_rate_basis_points"))


def default_payment_terms_days(db: Database) -> int:
    """Payment terms for new customers/suppliers when unspecified."""
    return int(setting_value(db, "defaults.payment_terms_days"))


def default_transport_tariff(db: Database) -> Tariff:
    """Transport tariff applied to new deliveries when unspecified."""
    values = {row["key"]: row["value"] for row in list_settings(db)}
    return Tariff(
        base_cents=int(values["defaults.transport_base_cents"]),
        per_km_cents=int(values["defaults.transport_per_km_cents"]),
        waiting_block_cents=int(values["defaults.transport_waiting_block_cents"]),
    ).validated()


def setting_values(conn: sqlite3.Connection, keys: tuple[str, ...]) -> Row:
    """Effective values for ``keys`` inside an existing transaction.

    Keyed by the part after the final dot, so callers read
    ``values["weekly_cap_minutes"]`` rather than repeating the
    full registry key at every use.
    """
    stored = _stored(conn)
    values: Row = {}
    for key in keys:
        setting = _definition(key)
        row = stored.get(key)
        values[key.rsplit(".", 1)[1]] = (
            _parse_stored(setting, str(row["value"])) if row is not None else setting.default
        )
    return values


def labour_limits(conn: sqlite3.Connection) -> Row:
    """Effective labour limits inside an existing transaction."""
    values = setting_values(
        conn,
        (
            "labour.overtime_threshold_minutes",
            "labour.daily_cap_minutes",
            "labour.weekly_cap_minutes",
        ),
    )
    if int(values["daily_cap_minutes"]) < int(values["overtime_threshold_minutes"]):
        raise DatabaseError(
            "labour.daily_cap_minutes is below labour.overtime_threshold_minutes",
            code="setting_value_invalid",
        )
    return values

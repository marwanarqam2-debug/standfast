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


SETTINGS: tuple[Setting, ...] = (
    Setting("company.name", "text", "Standfast", "company name printed on documents"),
    Setting("company.address", "text", "", "company address printed on documents"),
    Setting("company.tax_id", "text", "", "tax/VAT registration printed on documents"),
    Setting("company.email", "email", "", "company contact email on documents"),
    Setting("company.phone", "text", "", "company contact phone on documents"),
    Setting("company.currency_code", "text", "", "currency code shown beside amounts"),
    Setting("documents.footer", "text", "", "footer text printed on every document"),
    Setting(
        "defaults.tax_rate_basis_points",
        "int",
        0,
        "default tax rate for new invoices/quotes/orders (2000 = 20%)",
    ),
    Setting(
        "defaults.payment_terms_days",
        "int",
        30,
        "default payment terms for new customers/suppliers",
    ),
    Setting(
        "defaults.transport_base_cents",
        "cents",
        DEFAULT_BASE_CENTS,
        "default flat transport charge per trip",
    ),
    Setting(
        "defaults.transport_per_km_cents",
        "cents",
        DEFAULT_PER_KM_CENTS,
        "default transport charge per kilometre",
    ),
    Setting(
        "labour.overtime_threshold_minutes",
        "int",
        480,
        "worked minutes per day before overtime classification",
    ),
    Setting(
        "labour.daily_cap_minutes",
        "int",
        960,
        "maximum recorded minutes per member per day",
    ),
    Setting(
        "labour.weekly_cap_minutes",
        "int",
        3600,
        "maximum recorded minutes per member per week",
    ),
    Setting(
        "dispatch.average_speed_kmh",
        "int",
        40,
        "assumed average road speed for route arrival estimates",
    ),
    Setting(
        "dispatch.stop_service_minutes",
        "int",
        30,
        "minutes allowed at each delivery stop on a route",
    ),
    Setting(
        "dispatch.daily_driving_cap_minutes",
        "int",
        540,
        "maximum driving plus service minutes per driver per day",
    ),
    Setting(
        "sites.require_inductions",
        "int",
        0,
        "1 refuses scheduling a crew whose members lack a site induction",
    ),
    Setting(
        "credit.block_poor_score",
        "int",
        0,
        "1 refuses reserving hires for customers in the poor credit band",
    ),
    Setting(
        "credit.watch_score",
        "int",
        600,
        "scores below this put a customer on the credit watchlist",
    ),
    Setting(
        "environment.diesel_co2_grams_per_litre",
        "int",
        2680,
        "estimated CO2e grams per litre of diesel burned (carbon report)",
    ),
    Setting(
        "environment.gate_overstay_hours",
        "int",
        12,
        "hours on site before a gate movement counts as an overstay",
    ),
    Setting(
        "training.warning_days",
        "int",
        90,
        "days before card expiry the training matrix flags expiring",
    ),
    Setting(
        "webhooks.default_max_attempts",
        "int",
        5,
        "delivery attempts before a webhook event dead-letters",
    ),
    Setting(
        "defaults.transport_waiting_block_cents",
        "cents",
        DEFAULT_WAITING_BLOCK_CENTS,
        "default charge per started 15 minutes of waiting beyond 30 included",
    ),
)

_BY_KEY = {setting.key: setting for setting in SETTINGS}

# Inclusive bounds for int settings beyond the generic non-negative.
_INT_BOUNDS: dict[str, tuple[int, int | None]] = {
    "labour.overtime_threshold_minutes": (60, 720),
    "labour.daily_cap_minutes": (480, 1440),
    "labour.weekly_cap_minutes": (480, 10080),
    "dispatch.average_speed_kmh": (5, 120),
    "dispatch.stop_service_minutes": (0, 480),
    "dispatch.daily_driving_cap_minutes": (60, 1440),
    "sites.require_inductions": (0, 1),
    "credit.block_poor_score": (0, 1),
    "credit.watch_score": (0, 1000),
    "environment.diesel_co2_grams_per_litre": (0, 10000),
    "environment.gate_overstay_hours": (1, 168),
    "training.warning_days": (0, 365),
    "webhooks.default_max_attempts": (1, 10),
}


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
    bounds = _INT_BOUNDS.get(setting.key, (0, None))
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


def get_setting(db: Database, key: str) -> Row:
    """One setting with its effective value and where it came from."""
    setting = _definition(key)
    with db.read() as conn:
        row = fetch_one(conn, "SELECT * FROM settings WHERE key = ?", (setting.key,))
    if row is None:
        return {
            "key": setting.key,
            "kind": setting.kind,
            "value": setting.default,
            "default": setting.default,
            "source": "default",
            "description": setting.description,
            "updated_by": None,
            "updated_at": None,
        }
    return {
        "key": setting.key,
        "kind": setting.kind,
        "value": _parse_stored(setting, str(row["value"])),
        "default": setting.default,
        "source": "stored",
        "description": setting.description,
        "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
    }


def list_settings(db: Database) -> list[Row]:
    """Every setting, effective values, in registry order."""
    with db.read() as conn:
        stored = _stored(conn)
    rows = []
    for setting in SETTINGS:
        row = stored.get(setting.key)
        rows.append(
            {
                "key": setting.key,
                "kind": setting.kind,
                "value": _parse_stored(setting, str(row["value"]))
                if row is not None
                else setting.default,
                "default": setting.default,
                "source": "stored" if row is not None else "default",
                "description": setting.description,
                "updated_by": row["updated_by"] if row is not None else None,
                "updated_at": row["updated_at"] if row is not None else None,
            }
        )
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
            actor=actor,
            action="setting.set",
            entity_type="setting",
            entity_id=None,
            detail={"key": setting.key, "old_value": old, "new_value": cleaned},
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


def labour_limits(conn: sqlite3.Connection) -> Row:
    """Effective labour limits inside an existing transaction."""
    stored = _stored(conn)
    values: Row = {}
    for key in (
        "labour.overtime_threshold_minutes",
        "labour.daily_cap_minutes",
        "labour.weekly_cap_minutes",
    ):
        setting = _BY_KEY[key]
        row = stored.get(key)
        values[key.rsplit(".", 1)[1]] = (
            _parse_stored(setting, str(row["value"])) if row is not None else setting.default
        )
    if int(values["daily_cap_minutes"]) < int(values["overtime_threshold_minutes"]):
        raise DatabaseError(
            "labour.daily_cap_minutes is below labour.overtime_threshold_minutes",
            code="setting_value_invalid",
        )
    return values

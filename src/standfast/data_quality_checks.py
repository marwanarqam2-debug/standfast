"""The closed catalogue of data-quality checks.

Each check kind is one set-based query returning the offending
records; rules instantiate kinds with a severity and, for the
stale-draft kinds, a threshold. There is deliberately no way to
store arbitrary SQL in a rule -- a check that cannot be stated
here does not run. Closed/retired/inactive records are excluded
where the missing field no longer matters, so the violation
list stays actionable instead of historical.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

from standfast.store import Row, fetch_all


@dataclass(frozen=True)
class CheckSpec:
    entity_kind: str
    description: str
    sql: str
    needs_threshold: bool = False


def _missing(table: str, column: str, reference: str, where: str) -> str:
    # Identifiers are literals from the closed catalogue below,
    # never input; values are always bound parameters.
    return (
        f"SELECT id AS entity_id, {reference} AS entity_reference,"  # noqa: S608
        f" NULL AS observed_value FROM {table}"
        f" WHERE ({column} IS NULL OR TRIM({column}) = '') AND {where}"
        " ORDER BY id"
    )


CHECKS: dict[str, CheckSpec] = {
    "customer_missing_email": CheckSpec(
        "customer",
        "active or on-hold customers with no email address",
        _missing("customers", "email", "name", "status != 'closed'"),
    ),
    "customer_missing_phone": CheckSpec(
        "customer",
        "active or on-hold customers with no phone number",
        _missing("customers", "phone", "name", "status != 'closed'"),
    ),
    "site_missing_address": CheckSpec(
        "site",
        "sites of live customers with no address",
        "SELECT s.id AS entity_id, s.name AS entity_reference,"
        " NULL AS observed_value FROM sites s"
        " JOIN customers c ON c.id = s.customer_id"
        " WHERE (s.address IS NULL OR TRIM(s.address) = '')"
        " AND c.status != 'closed' ORDER BY s.id",
    ),
    "component_zero_replacement_cost": CheckSpec(
        "component",
        "active components with no replacement cost (damage is unpriced)",
        "SELECT id AS entity_id, sku AS entity_reference,"
        " replacement_cost_cents AS observed_value FROM components"
        " WHERE status = 'active' AND replacement_cost_cents = 0 ORDER BY id",
    ),
    "component_missing_weight": CheckSpec(
        "component",
        "active components with no recorded weight (load planning is blind)",
        "SELECT id AS entity_id, sku AS entity_reference,"
        " weight_grams AS observed_value FROM components"
        " WHERE status = 'active' AND weight_grams = 0 ORDER BY id",
    ),
    "component_zero_hire_rate": CheckSpec(
        "component",
        "active components with no weekly hire rate",
        "SELECT id AS entity_id, sku AS entity_reference,"
        " weekly_hire_rate_cents AS observed_value FROM components"
        " WHERE status = 'active' AND weekly_hire_rate_cents = 0 ORDER BY id",
    ),
    "crew_member_missing_rate": CheckSpec(
        "crew_member",
        "active crew members with no hourly rate (labour costing is blind)",
        "SELECT id AS entity_id, name AS entity_reference,"
        " hourly_rate_cents AS observed_value FROM crew_members"
        " WHERE active = 1 AND hourly_rate_cents = 0 ORDER BY id",
    ),
    "supplier_missing_email": CheckSpec(
        "supplier",
        "active suppliers with no email address",
        _missing("suppliers", "email", "name", "status = 'active'"),
    ),
    "vehicle_missing_payload": CheckSpec(
        "vehicle",
        "vehicles in service with no recorded payload",
        "SELECT id AS entity_id, registration AS entity_reference,"
        " payload_kg AS observed_value FROM vehicles"
        " WHERE status != 'retired' AND payload_kg = 0 ORDER BY id",
    ),
    "stale_draft_hire": CheckSpec(
        "hire",
        "draft hires older than the threshold in days",
        "SELECT id AS entity_id, reference AS entity_reference,"
        " CAST(julianday(?) - julianday(date(created_at)) AS INTEGER)"
        "   AS observed_value FROM hires"
        " WHERE status = 'draft' AND date(created_at) < ? ORDER BY id",
        needs_threshold=True,
    ),
    "stale_draft_quote": CheckSpec(
        "quote",
        "draft quotes older than the threshold in days",
        "SELECT id AS entity_id, reference AS entity_reference,"
        " CAST(julianday(?) - julianday(date(created_at)) AS INTEGER)"
        "   AS observed_value FROM quotes"
        " WHERE status = 'draft' AND date(created_at) < ? ORDER BY id",
        needs_threshold=True,
    ),
    "hire_without_site": CheckSpec(
        "hire",
        "live hires with no site recorded",
        "SELECT id AS entity_id, reference AS entity_reference,"
        " NULL AS observed_value FROM hires"
        " WHERE site_id IS NULL AND status IN ('reserved', 'on_hire')"
        " ORDER BY id",
    ),
}

CHECK_KINDS = tuple(CHECKS)


def run_check(
    conn: sqlite3.Connection, check_kind: str, *, run_on: date, threshold_days: int | None
) -> list[Row]:
    spec = CHECKS[check_kind]
    if spec.needs_threshold:
        assert threshold_days is not None
        cutoff = run_on - timedelta(days=threshold_days)
        return fetch_all(conn, spec.sql, (run_on.isoformat(), cutoff.isoformat()))
    return fetch_all(conn, spec.sql)

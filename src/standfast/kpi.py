"""KPI snapshots: the headline numbers, frozen per day.

The registry is the contract: key, unit, meaning, extraction from
live metrics. Ratio KPIs are exact basis points, ``None`` on a zero
denominator. Capture is idempotent per day unless ``replace``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.errors import NotFoundError
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import require_actor, require_date_range

# (value, numerator, denominator); numerator/denominator only for ratios.
Extracted = tuple[int | None, int | None, int | None]


def _plain(value: Any) -> Extracted:
    return (int(value), None, None)


def _ratio(numerator: Any, denominator: Any) -> Extracted:
    num, den = int(numerator), int(denominator)
    value = basis_points(num, den)
    return (value, num, den)


@dataclass(frozen=True)
class Kpi:
    key: str
    unit: str
    description: str
    extract: Callable[[Row], Extracted]


def _at(metrics: Row, path: str) -> Any:
    node: Any = metrics
    for part in path.split("."):
        node = node[part]
    return node


def _plain_kpi(key: str, unit: str, description: str, path: str) -> Kpi:
    return Kpi(key, unit, description, lambda m: _plain(_at(m, path)))


def _ratio_kpi(
    key: str, description: str, numerator: str, denominator: str | tuple[str, ...]
) -> Kpi:
    def extract(m: Row) -> Extracted:
        den = (
            sum(int(_at(m, part)) for part in denominator)
            if isinstance(denominator, tuple)
            else _at(m, denominator)
        )
        return _ratio(_at(m, numerator), den)

    return Kpi(key, "bp", description, extract)


# Plain KPIs are one metrics path; ratios name numerator/denominator.
# One row per KPI: (kind, key, unit, description, metrics path),
# ratios adding the denominator path (or paths, summed). Order is
# the registry order; extraction mechanics live in the builders.
_KPI_SPECS: tuple[tuple[Any, ...], ...] = (
    ("plain", "hires_on_hire", "hires", "hires currently out", "hires.by_status.on_hire"),
    ("plain", "hires_overdue", "hires", "on-hire hires past expected end", "hires.overdue"),
    ("plain", "units_out", "units", "units outstanding on on-hire hires", "hires.units_out"),
    (
        "plain",
        "units_committed",
        "units",
        "units promised to reserved and on-hire hires",
        "hires.units_committed",
    ),
    ("plain", "serviceable_stock", "units", "owned minus damaged minus lost", "stock.serviceable"),
    ("plain", "available_units", "units", "serviceable units not committed", "stock.available"),
    (
        "ratio",
        "utilisation_bp",
        "bp",
        "committed units over serviceable stock",
        "hires.units_committed",
        "stock.serviceable",
    ),
    ("plain", "customers_active", "customers", "active customers", "customers.by_status.active"),
    ("plain", "jobs_overdue", "jobs", "open jobs scheduled before today", "jobs.overdue"),
    (
        "plain",
        "inspections_overdue",
        "hires",
        "hires past their inspection due date",
        "inspections.overdue",
    ),
    (
        "plain",
        "open_critical_defects",
        "defects",
        "open critical inspection defects",
        "inspections.open_critical_defects",
    ),
    (
        "plain",
        "outstanding_cents",
        "cents",
        "positive invoice balances owed",
        "invoices.outstanding_cents",
    ),
    (
        "plain",
        "overdue_balance_cents",
        "cents",
        "overdue invoice balances",
        "invoices.overdue_balance_cents",
    ),
    (
        "plain",
        "revenue_invoiced_cents",
        "cents",
        "issued invoice totals, all time",
        "invoices.revenue_invoiced_cents",
    ),
    (
        "plain",
        "collected_cents",
        "cents",
        "payments collected, all time",
        "invoices.collected_cents",
    ),
    (
        "ratio",
        "collection_bp",
        "bp",
        "collected over invoiced, all time",
        "invoices.collected_cents",
        "invoices.revenue_invoiced_cents",
    ),
    ("plain", "quotes_total", "quotes", "quotes ever created", "quotes.quotes_total"),
    (
        "ratio",
        "quote_acceptance_bp",
        "bp",
        "accepted-or-converted over decided quotes",
        "quotes.accepted_or_converted",
        "quotes.decided",
    ),
    (
        "ratio",
        "quote_conversion_bp",
        "bp",
        "converted over accepted-or-converted quotes",
        "quotes.converted",
        "quotes.accepted_or_converted",
    ),
    (
        "plain",
        "tenders_open_weighted_cents",
        "cents",
        "probability-weighted open tender value",
        "tenders.open_weighted_value_cents",
    ),
    (
        "ratio",
        "tender_win_rate_bp",
        "bp",
        "won over won-plus-lost tenders",
        "tenders.by_status.won",
        ("tenders.by_status.won", "tenders.by_status.lost"),
    ),
    (
        "plain",
        "hp_arrears_cents",
        "cents",
        "hire-purchase instalments due and unpaid",
        "hire_purchase.arrears_cents",
    ),
    ("plain", "gate_on_site", "movements", "vehicles/visitors currently on site", "gate.on_site"),
    (
        "plain",
        "intake_pending",
        "orders",
        "EDI orders awaiting a decision",
        "intake.by_status.pending",
    ),
    (
        "plain",
        "webhook_queued_events",
        "events",
        "webhook events waiting in the outbox",
        "webhooks.by_status.queued",
    ),
    (
        "plain",
        "webhook_dead_events",
        "events",
        "webhook events dead-lettered after exhausting attempts",
        "webhooks.by_status.dead",
    ),
    (
        "plain",
        "training_waitlisted",
        "bookings",
        "members waitlisted for a training place",
        "training.waitlisted",
    ),
    (
        "plain",
        "units_quarantined",
        "units",
        "units held in quarantine after failed batch tests",
        "testing.units_quarantined",
    ),
    (
        "plain",
        "vehicles_out_of_service",
        "vehicles",
        "vehicles blocked by an open critical defect",
        "fleet.vehicles_out_of_service",
    ),
    (
        "plain",
        "requests_open",
        "requests",
        "customer service requests still open",
        "requests.open_requests",
    ),
    (
        "plain",
        "requests_sla_breached",
        "requests",
        "open service requests past their SLA due date",
        "requests.sla_breached_open",
    ),
    (
        "plain",
        "segregation_findings",
        "records",
        "same actor on both sides of a segregated pair",
        "audit.segregation_findings",
    ),
    (
        "plain",
        "dormant_actors_90d",
        "actors",
        "actors with no mutation in 90 days",
        "audit.dormant_actors_90d",
    ),
    (
        "plain",
        "simulation_runs_30d",
        "runs",
        "what-if projection runs in the last 30 days",
        "simulation.runs_last_30_days",
    ),
    (
        "plain",
        "red_scaffold_tags",
        "tags",
        "active red do-not-use scaffold tags",
        "scaffold_tags.red_tags",
    ),
    (
        "plain",
        "capacity_draft_overflow_units",
        "units",
        "projected overflow in draft capacity plans",
        "capacity.draft_overflow_units",
    ),
    (
        "plain",
        "open_dispute_cents",
        "cents",
        "amount contested in open customer disputes",
        "disputes.open_amount_cents",
    ),
    (
        "plain",
        "weather_storm_records_30d",
        "records",
        "active storm weather records in the last 30 days",
        "weather.storm_records_last_30_days",
    ),
    (
        "plain",
        "subcontractor_open_critical_defects",
        "defects",
        "open critical subcontractor defects",
        "subcontractor_depth.open_critical_defects",
    ),
    (
        "plain",
        "disposal_awaiting_settlement_cents",
        "cents",
        "awarded disposal proceeds not yet settled",
        "disposal.awaiting_settlement_cents",
    ),
    (
        "plain",
        "active_programmes",
        "programmes",
        "multi-site programmes currently active",
        "programmes.active_programmes",
    ),
    (
        "plain",
        "late_open_phases",
        "phases",
        "open programme phases past planned end",
        "programmes.late_open_phases",
    ),
    (
        "ratio",
        "waiver_loss_ratio_bp",
        "bp",
        "waiver claim offsets over premiums written",
        "waivers.offset_cents",
        "waivers.premium_cents",
    ),
    (
        "plain",
        "overdue_investigations",
        "investigations",
        "live incident investigations past their due date",
        "investigations.overdue_investigations",
    ),
    (
        "ratio",
        "investigation_signoff_rate_bp",
        "bp",
        "signed-off over concluded-or-signed-off investigations",
        "investigations.signed_off",
        "investigations.concluded_or_signed_off",
    ),
    (
        "ratio",
        "request_sla_attainment_bp",
        "bp",
        "SLA-met over decided service requests",
        "requests.sla_met",
        ("requests.sla_met", "requests.sla_missed", "requests.sla_breached_open"),
    ),
    (
        "plain",
        "pending_approvals_past_expiry",
        "chains",
        "pending approval chains past their expiry date",
        "approvals.pending_past_expiry",
    ),
    (
        "plain",
        "latest_data_quality_violations",
        "violations",
        "violations in the latest data-quality run",
        "data_quality.latest_run_violations",
    ),
    (
        "plain",
        "components_past_expected_life",
        "lines",
        "component lines past their expected life still in service",
        "lifecycle.past_expected_life",
    ),
    (
        "plain",
        "contracts_expiring_within_90_days",
        "contracts",
        "active framework contracts ending within 90 days",
        "contracts.expiring_within_90_days",
    ),
    (
        "plain",
        "published_roster_periods",
        "periods",
        "published crew roster periods",
        "roster.published_periods",
    ),
    (
        "plain",
        "competency_assessments_expiring_90_days",
        "assessments",
        "competency assessments expiring within 90 days",
        "competency.assessments_expiring_90_days",
    ),
    (
        "plain",
        "yard_audit_actions_overdue",
        "actions",
        "open yard-audit actions past their due date",
        "yard_audits.overdue_actions",
    ),
    (
        "plain",
        "portal_grants_expiring_30_days",
        "grants",
        "active portal access grants expiring within 30 days",
        "portal_access.grants_expiring_30_days",
    ),
    (
        "plain",
        "telematics_stale_vehicles_7_days",
        "vehicles",
        "active vehicles with no telematics ping in 7 days",
        "telematics.stale_vehicles_7_days",
    ),
    (
        "plain",
        "design_template_uses",
        "uses",
        "design library template instantiations",
        "design_library.uses",
    ),
    (
        "plain",
        "extension_requests_pending",
        "requests",
        "hire extension requests awaiting a decision",
        "extensions.by_status.pending",
    ),
    (
        "plain",
        "experiments_due_for_conclusion",
        "experiments",
        "running pricing experiments past their window",
        "experiments.due_for_conclusion",
    ),
    (
        "plain",
        "dismantle_plans_overdue",
        "plans",
        "active dismantle plans past their planned end",
        "dismantle.overdue_active",
    ),
    (
        "plain",
        "renewal_cases_overdue",
        "cases",
        "open insurance renewal cases past their due date",
        "renewals.overdue_open",
    ),
    (
        "plain",
        "handovers_expired_live",
        "certificates",
        "issued handover certificates past their inspection expiry",
        "handovers.expired_live",
    ),
    (
        "plain",
        "supplier_reviews_open_over_30_days",
        "cases",
        "supplier review cases open more than 30 days",
        "supplier_reviews.open_over_30_days",
    ),
    (
        "plain",
        "customers_health_watch",
        "customers",
        "customers whose latest health snapshot is watch or at risk",
        "customer_health.latest_watch_or_worse",
    ),
)

KPIS: tuple[Kpi, ...] = tuple(
    _plain_kpi(spec[1], spec[2], spec[3], spec[4])
    if spec[0] == "plain"
    else _ratio_kpi(spec[1], spec[3], spec[4], spec[5])
    for spec in _KPI_SPECS
)


KPI_KEYS: tuple[str, ...] = tuple(kpi.key for kpi in KPIS)
_BY_KEY = {kpi.key: kpi for kpi in KPIS}


def kpi_definition(key: str) -> Kpi:
    cleaned = key.strip().lower()
    if cleaned not in _BY_KEY:
        raise NotFoundError(
            f"unknown KPI {key!r}; known keys: {', '.join(KPI_KEYS)}", code="kpi_unknown"
        )
    return _BY_KEY[cleaned]


def list_kpi_definitions() -> list[Row]:
    return [{"key": kpi.key, "unit": kpi.unit, "description": kpi.description} for kpi in KPIS]


def _snapshot_row(conn: sqlite3.Connection, snapshot_id: int) -> Row:
    snapshot = fetch_required(conn, "SELECT * FROM kpi_snapshots WHERE id = ?", (snapshot_id,))
    values = fetch_all(
        conn,
        "SELECT kpi_key, value, numerator, denominator, unit FROM kpi_snapshot_values"
        " WHERE snapshot_id = ? ORDER BY kpi_key",
        (snapshot_id,),
    )
    snapshot["values"] = {str(row["kpi_key"]): row for row in values}
    return snapshot


def capture_snapshot(db: Database, *, actor: str, as_of: date, replace: bool = False) -> Row:
    """Freeze today's (or ``as_of``'s) headline KPIs; idempotent per day."""
    actor = require_actor(actor)
    metrics = collect_metrics(db, as_of=as_of)
    extracted = [(kpi, kpi.extract(metrics)) for kpi in KPIS]
    with db.transaction() as conn:
        existing = fetch_one(
            conn, "SELECT id FROM kpi_snapshots WHERE as_of = ?", (as_of.isoformat(),)
        )
        if existing is not None and not replace:
            snapshot = _snapshot_row(conn, int(existing["id"]))
            snapshot["created"] = False
            snapshot["replaced"] = False
            return snapshot
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO kpi_snapshots (as_of, created_by, created_at) VALUES (?, ?, ?)",
                (as_of.isoformat(), actor, db.now_iso()),
            )
            snapshot_id = int(cursor.lastrowid or 0)
            created = True
        else:
            snapshot_id = int(existing["id"])
            conn.execute("DELETE FROM kpi_snapshot_values WHERE snapshot_id = ?", (snapshot_id,))
            conn.execute(
                "UPDATE kpi_snapshots SET replaced_by = ?, replaced_at = ? WHERE id = ?",
                (actor, db.now_iso(), snapshot_id),
            )
            created = False
        for kpi, (value, numerator, denominator) in extracted:
            conn.execute(
                "INSERT INTO kpi_snapshot_values"
                " (snapshot_id, kpi_key, value, numerator, denominator, unit)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (snapshot_id, kpi.key, value, numerator, denominator, kpi.unit),
            )
        db.audit(
            conn,
            actor,
            "kpi.capture" if created else "kpi.replace",
            "kpi_snapshot",
            snapshot_id,
            {"as_of": as_of.isoformat(), "kpi_count": len(extracted)},
        )
        snapshot = _snapshot_row(conn, snapshot_id)
    snapshot["created"] = created
    snapshot["replaced"] = not created
    return snapshot


def get_snapshot(db: Database, *, as_of: date | None = None) -> Row:
    """One snapshot by day, or the latest when ``as_of`` is omitted."""
    with db.read() as conn:
        if as_of is None:
            row = fetch_one(conn, "SELECT id FROM kpi_snapshots ORDER BY as_of DESC LIMIT 1")
        else:
            row = fetch_one(
                conn, "SELECT id FROM kpi_snapshots WHERE as_of = ?", (as_of.isoformat(),)
            )
        if row is None:
            label = as_of.isoformat() if as_of else "any day"
            raise NotFoundError(
                f"no KPI snapshot for {label}; capture one first", code="kpi_snapshot_missing"
            )
        return _snapshot_row(conn, int(row["id"]))


def list_snapshots(
    db: Database, *, from_date: date | None = None, to_date: date | None = None
) -> list[Row]:
    if from_date is not None and to_date is not None:
        require_date_range(from_date, to_date, start_field="from", end_field="to")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT s.*, COUNT(v.id) AS value_count FROM kpi_snapshots s"
            " LEFT JOIN kpi_snapshot_values v ON v.snapshot_id = s.id"
            " WHERE (? IS NULL OR s.as_of >= ?) AND (? IS NULL OR s.as_of <= ?)"
            " GROUP BY s.id ORDER BY s.as_of",
            (
                from_date.isoformat() if from_date else None,
                from_date.isoformat() if from_date else None,
                to_date.isoformat() if to_date else None,
                to_date.isoformat() if to_date else None,
            ),
        )

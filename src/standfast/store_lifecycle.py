"""Lifecycle status counts and transitions for the SQLite store.

Split from :mod:`standfast.store` at the lifecycle seam: the
closed identifier allowlists, zero-filled status counts/totals and
the one guard-update-audit-reread transition live here, while
``Database`` keeps connections, migrations and transactions.
``store`` re-exports the helpers, so call sites keep one import
home and identifiers still never come from input.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from standfast.errors import StandfastError, StateError
from standfast.store_rows import Row, fetch_all
from standfast.validate import require_actor, require_status

if TYPE_CHECKING:
    from standfast.store import Database


# Tables whose rows carry a lifecycle ``status`` column that summary
# reports count. Identifiers are never taken from input: the table
# and amount column must be named here, in code, or the helper
# refuses -- the same closed-allowlist rule as references.py.
_STATUS_COUNT_TABLES = frozenset(
    {
        "approval_chains",
        "assets",
        "budgets",
        "call_off_orders",
        "capacity_plans",
        "chart_of_accounts",
        "deduction_rules",
        "waiver_products",
        "checklist_inspections",
        "checklist_templates",
        "compliance_obligations",
        "contracts",
        "crews",
        "cross_hire_orders",
        "customers",
        "design_templates",
        "designs",
        "disposal_lots",
        "disputes",
        "erection_plans",
        "gate_movements",
        "hire_waivers",
        "hires",
        "hire_extension_requests",
        "hp_agreements",
        "incident_investigations",
        "insurance_claims",
        "insurance_policies",
        "insurance_renewal_cases",
        "handover_certificates",
        "supplier_review_cases",
        "intake_orders",
        "investigation_recommendations",
        "jobs",
        "journal_periods",
        "kits",
        "notifications",
        "onboarding_cases",
        "optimisation_runs",
        "pay_runs",
        "portal_access_grants",
        "portal_packs",
        "price_lists",
        "programmes",
        "quality_audits",
        "quality_corrective_actions",
        "quotes",
        "report_definitions",
        "roster_periods",
        "route_plans",
        "scaffold_tags",
        "service_requests",
        "shift_patterns",
        "simulation_scenarios",
        "snags",
        "subcontractor_invoices",
        "subcontractor_rates",
        "subcontractor_work_orders",
        "subcontractors",
        "tagged_units",
        "tenders",
        "test_regimes",
        "timesheets",
        "training_bookings",
        "transfer_orders",
        "vehicle_inspections",
        "vehicles",
        "waste_consignments",
        "weather_records",
        "webhook_events",
        "yard_audits",
        "yard_locations",
        "yards",
        "suppliers",
        "waste_streams",
        "maintenance_schedules",
        "certification_types",
        "pricing_experiments",
        "dismantle_plans",
        "welfare_checks",
        "welfare_actions",
        "near_miss_log",
        "design_checks",
        "design_check_findings",
        "slotting_plans",
    }
)
_STATUS_AMOUNT_COLUMNS = frozenset({"amount_cents", "total_cents"})
_STATUS_COLUMNS = frozenset({"status", "result", "kind"})


def status_counts(
    conn: sqlite3.Connection,
    table: str,
    statuses: tuple[str, ...],
    *,
    column: str = "status",
) -> dict[str, int]:
    """Row counts per lifecycle status, zero-filled.

    Every summary report used to repeat the same GROUP BY query
    plus a zero-fill dict; the contract -- every named status
    present, zero when none -- lives here. A status in the table
    but not named by the caller is a schema/code mismatch and is
    surfaced, never silently dropped or folded in.
    """
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"status_counts table not allowlisted: {table}")
    if column not in _STATUS_COLUMNS:
        raise AssertionError(f"status_counts column not allowlisted: {column}")
    counts = {status: 0 for status in statuses}
    query = f"SELECT {column} AS bucket, COUNT(*) AS n FROM {table} GROUP BY {column}"  # noqa: S608 - allowlisted identifiers
    for row in fetch_all(conn, query):
        status = str(row["bucket"])
        if status not in counts:
            raise AssertionError(f"{table} holds unnamed status {status!r}")
        counts[status] = int(row["n"])
    return counts


def status_totals(
    conn: sqlite3.Connection,
    table: str,
    statuses: tuple[str, ...],
    amount_column: str,
) -> dict[str, dict[str, int]]:
    """Count and exact-cent total per lifecycle status, zero-filled."""
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"status_totals table not allowlisted: {table}")
    if amount_column not in _STATUS_AMOUNT_COLUMNS:
        raise AssertionError(f"status_totals column not allowlisted: {amount_column}")
    totals = {status: {"count": 0, "amount_cents": 0} for status in statuses}
    # Allowlisted table and column only; values stay bound elsewhere.
    query = (
        f"SELECT status, COUNT(*) AS n, COALESCE(SUM({amount_column}), 0)"  # noqa: S608
        f" AS cents FROM {table} GROUP BY status"
    )
    for row in fetch_all(conn, query):
        status = str(row["status"])
        if status not in totals:
            raise AssertionError(f"{table} holds unnamed status {status!r}")
        totals[status] = {"count": int(row["n"]), "amount_cents": int(row["cents"])}
    return totals


# Columns a lifecycle transition may write beside ``status`` itself:
# the decision stamps every lifecycle repeats (who/when/why). A
# transition naming anything else is a programming error, refused
# here rather than assembled into SQL.
_TRANSITION_COLUMNS = frozenset(
    {
        "status",
        "cancel_reason",
        "cancelled_by",
        "cancelled_at",
        "cancelled_on",
        "closed_by",
        "closed_at",
        "closed_on",
        "completed_by",
        "completed_at",
        "completed_on",
        "decided_by",
        "decided_at",
        "decided_on",
        "decision_reason",
        "archived_by",
        "archived_at",
        "archived_on",
        "revoked_by",
        "revoked_at",
        "revoked_on",
        "revoke_reason",
        "rejected_by",
        "rejected_at",
        "rejected_on",
        "rejection_reason",
        "approved_by",
        "approved_at",
        "approved_on",
        "withdrawn_by",
        "withdrawn_at",
        "withdrawn_on",
        "withdraw_reason",
        "applied_by",
        "applied_at",
        "applied_on",
        "expired_by",
        "expired_at",
        "void_reason",
        "voided_by",
        "voided_at",
        "retire_reason",
        "retired_on",
        "retired_at",
        "retired_by",
        "termination_reason",
        "terminated_at",
        "terminated_by",
        "activated_at",
        "activated_by",
        "reason",
        "notes",
        "updated_by",
        "updated_at",
        "opens_on",
        "closes_on",
        "started_on",
        "started_by",
        "closure_notes",
        "reviewed_by",
        "reviewed_on",
        "review_notes",
        "verdict",
        "summary",
        "evidence",
        "resolved_by",
        "resolved_on",
        "resolution",
    }
)


def transition_row(
    db: Database,
    actor: str,
    table: str,
    row_id: int,
    fetch: Callable[[sqlite3.Connection, int], Row],
    allowed: tuple[str, ...],
    updates: dict[str, Any],
    *,
    action: str,
    entity_type: str,
    code: str,
    label: str = "",
    tail: str = "",
    message: Callable[[Row], str] | None = None,
    detail: dict[str, Any] | Callable[[Row], dict[str, Any]] | None = None,
    guard: Callable[[sqlite3.Connection, Row], None] | None = None,
    error: type[StandfastError] = StateError,
) -> Row:
    """One lifecycle transition: guard, update, audit, re-read.

    Every simple lifecycle step (pause, archive, cancel, reject)
    used to repeat the same transaction block: re-read the row
    inside ``BEGIN IMMEDIATE``, refuse a status that forbids the
    step with the caller's stable code and message shape, write
    the new status and its decision stamps, audit with the actor,
    and return the fresh row. The caller states what differs --
    table, allowed-from statuses, the columns written, the audit
    action and the message label/tail; an optional ``guard`` runs
    inside the same transaction after the status check, for the
    extra rule (system account, empty budget, open phases) that
    only this transition carries. The mechanics live here.
    Table and column identifiers come only from the closed
    allowlists above, never from input; values stay bound.
    """
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"transition_row table not allowlisted: {table}")
    unknown = sorted(set(updates) - _TRANSITION_COLUMNS)
    if unknown or "status" not in updates:
        raise AssertionError(f"transition_row updates not allowlisted: {sorted(updates)}")
    actor = require_actor(actor)
    assignments = ", ".join(f"{column} = ?" for column in updates)
    with db.transaction() as conn:
        row = fetch(conn, row_id)
        require_status(
            row,
            allowed,
            message(row) if message else None,
            code=code,
            label=label,
            tail=tail,
            error=error,
        )
        if guard is not None:
            guard(conn, row)
        conn.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",  # noqa: S608 - allowlisted identifiers
            (*updates.values(), row_id),
        )
        db.audit(
            conn, actor, action, entity_type, row_id, detail(row) if callable(detail) else detail
        )
        return fetch(conn, row_id)

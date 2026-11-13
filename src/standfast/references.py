"""Human references: ``SF-000001``, ``INV-000042``, one allocator.

Every record a person might quote on the phone gets a prefixed,
zero-padded reference derived from its row id. Creation inserts a
``pending`` placeholder (the column is unique and not null), then
this module stamps the real reference inside the same transaction,
so a pending reference can never be committed. Table names come
from a closed allowlist -- identifiers are never taken from input.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ValidationError

# Every table whose rows carry a stamped reference. Doctor checks
# this same list for pending placeholders, so a new referenced
# table is covered by both the allocator and the check at once.
REFERENCE_TABLES = frozenset(
    {
        "approval_chains",
        "assets",
        "budgets",
        "capacity_plans",
        "disposal_lots",
        "disputes",
        "call_off_orders",
        "checklist_inspections",
        "compliance_obligations",
        "component_tests",
        "contracts",
        "cross_hire_orders",
        "credit_notes",
        "data_quality_rules",
        "data_quality_runs",
        "deliveries",
        "erection_plans",
        "design_templates",
        "designs",
        "goods_receipts",
        "hires",
        "handover_certificates",
        "hire_extension_requests",
        "hp_agreements",
        "incidents",
        "incident_investigations",
        "insurance_claims",
        "insurance_policies",
        "insurance_renewal_cases",
        "intake_batches",
        "invoices",
        "jobs",
        "load_checks",
        "journal_entries",
        "onboarding_cases",
        "optimisation_runs",
        "pay_runs",
        "permits",
        "portal_access_grants",
        "portal_packs",
        "pricing_experiments",
        "dismantle_plans",
        "hire_waivers",
        "programmes",
        "waiver_claims",
        "quality_audit_findings",
        "quality_audits",
        "yard_audits",
        "purchase_orders",
        "quotes",
        "repair_orders",
        "risk_assessments",
        "roster_periods",
        "route_plans",
        "scaffold_tags",
        "service_requests",
        "simulation_scenarios",
        "snags",
        "stocktakes",
        "subcontractor_invoices",
        "subcontractor_work_orders",
        "subcontractors",
        "supplier_review_cases",
        "tenders",
        "transfer_orders",
        "vehicle_inspections",
        "waste_consignments",
        "weather_records",
        "welfare_checks",
        "near_miss_log",
        "design_checks",
        "slotting_plans",
    }
)


def assign_reference(conn: sqlite3.Connection, table: str, row_id: int, prefix: str) -> str:
    """Stamp ``{prefix}-{row_id:06d}`` onto a just-inserted row."""
    if table not in REFERENCE_TABLES:
        raise ValidationError(f"no references for table {table!r}", code="reference_table")
    reference = f"{prefix}-{row_id:06d}"
    conn.execute(f"UPDATE {table} SET reference = ? WHERE id = ?", (reference, row_id))  # noqa: S608
    return reference

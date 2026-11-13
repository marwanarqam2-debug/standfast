"""Export nesting: which entities ride inside their parent.

Split from :mod:`standfast.export_registry` at the nesting seam:
the registry owns entities and columns, this module owns the
parent/child shape of the JSON envelope. ``TOP_LEVEL_ENTITIES``
is everything that is not a nested child.
"""

from __future__ import annotations

from standfast.export_registry import EXPORT_ENTITIES

# Parent entity -> (child entity, foreign key on the child, JSON key).
NESTED: dict[str, tuple[str, str, str]] = {
    "hires": ("hire_lines", "hire_id", "lines"),
    "invoices": ("invoice_lines", "invoice_id", "lines"),
    "quotes": ("quote_lines", "quote_id", "lines"),
    "crews": ("crew_members", "crew_id", "members"),
    "price_lists": ("price_list_items", "price_list_id", "items"),
    "timesheets": ("timesheet_entries", "timesheet_id", "entries"),
    "transfer_orders": ("transfer_order_lines", "transfer_order_id", "lines"),
    "contracts": ("contract_rebate_tiers", "contract_id", "rebate_tiers"),
    "call_off_orders": ("call_off_lines", "call_off_order_id", "lines"),
    "assets": ("depreciation_entries", "asset_id", "entries"),
    "insurance_policies": ("insurance_claims", "policy_id", "claims"),
    "subcontractors": ("subcontractor_work_orders", "subcontractor_id", "work_orders"),
    "route_plans": ("route_stops", "route_plan_id", "stops"),
    "toolbox_talks": ("toolbox_attendees", "talk_id", "attendees"),
    "budgets": ("budget_lines", "budget_id", "lines"),
    "tenders": ("tender_checklist_items", "tender_id", "checklist"),
    "kits": ("kit_items", "kit_id", "items"),
    "tagged_units": ("scan_events", "tagged_unit_id", "scan_events"),
    "hp_agreements": ("hp_lines", "agreement_id", "lines"),
    "waste_streams": ("waste_consignments", "stream_id", "consignments"),
    "intake_batches": ("intake_orders", "batch_id", "orders"),
    "intake_orders": ("intake_order_lines", "order_id", "lines"),
    "kpi_snapshots": ("kpi_snapshot_values", "snapshot_id", "values"),
    "report_definitions": ("report_definition_history", "definition_id", "history"),
    "webhook_subscriptions": ("webhook_events", "subscription_id", "events"),
    "webhook_events": ("webhook_attempts", "event_id", "attempts"),
    "training_courses": ("training_sessions", "course_id", "sessions"),
    "training_sessions": ("training_bookings", "session_id", "bookings"),
    "journal_entries": ("journal_lines", "entry_id", "lines"),
    "pay_runs": ("pay_run_lines", "pay_run_id", "lines"),
    "erection_plans": ("erection_steps", "plan_id", "steps"),
    "vehicle_inspections": ("vehicle_defects", "inspection_id", "defects"),
    "simulation_scenarios": ("simulation_purchases", "scenario_id", "purchases"),
    "optimisation_runs": ("optimisation_lines", "run_id", "lines"),
    "checklist_templates": ("checklist_items", "template_id", "items"),
    "checklist_inspections": ("checklist_results", "checklist_inspection_id", "results"),
    "portal_packs": ("portal_pack_generations", "pack_id", "generations"),
    "scaffold_tags": ("scaffold_tag_history", "tag_id", "history"),
    "capacity_plans": ("capacity_plan_lines", "plan_id", "lines"),
    "disputes": ("dispute_evidence", "dispute_id", "evidence"),
    "disposal_lots": ("disposal_lot_items", "lot_id", "items"),
    "approval_chains": ("approval_steps", "chain_id", "steps"),
    "data_quality_runs": ("data_quality_violations", "run_id", "violations"),
    "roster_periods": ("roster_assignments", "period_id", "assignments"),
    "welfare_checks": ("welfare_actions", "welfare_check_id", "actions"),
    "design_checks": ("design_check_findings", "design_check_id", "findings"),
    "slotting_plans": ("slotting_plan_lines", "slotting_plan_id", "lines"),
}

TOP_LEVEL_ENTITIES: tuple[str, ...] = tuple(
    entity for entity in EXPORT_ENTITIES if entity not in {child for child, _, _ in NESTED.values()}
)

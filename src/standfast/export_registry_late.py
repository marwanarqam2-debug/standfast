"""Late export entities: disposal, quality, onboarding, rounds 29-30.

Split from :mod:`standfast.export_registry` at the size cap;
the registry there merges this spec unchanged, in order.
"""

from __future__ import annotations

ENTITY_SPEC_LATE: dict[str, str] = {
    "disposal_lots": (
        "id reference title status reserve_cents opens_on closes_on "
        "created_by created_at awarded_bid_id awarded_by awarded_on "
        "proceeds_cents book_value_cents cost_cents accumulated_cents "
        "gain_loss_cents settled_on settled_by payment_reference "
        "cancel_reason notes"
    ),
    "disposal_lot_items": (
        "id lot_id asset_id component_id quantity description "
        "book_value_cents cost_cents accumulated_cents "
        "allocated_proceeds_cents created_at"
    ),
    "disposal_bids": (
        "id lot_id bidder_name bidder_email amount_cents bid_on status "
        "recorded_by created_at withdrawn_by withdrawn_reason"
    ),
    "quality_audits": (
        "id reference title scope_kind yard_id site_id customer_id process_name "
        "auditor scheduled_on due_on status started_on started_by completed_on "
        "completed_by closed_on closed_by closure_notes cancel_reason notes "
        "created_by created_at"
    ),
    "quality_audit_findings": (
        "id reference audit_id category severity description requirement_ref "
        "incident_id defect_id status raised_by raised_at closed_by closed_on "
        "closure_evidence"
    ),
    "quality_corrective_actions": (
        "id finding_id description owner due_on status completed_by "
        "completed_on completion_note verified_by verified_on "
        "verification_note cancel_reason created_by created_at"
    ),
    "onboarding_cases": (
        "id reference company_name contact_name email phone address "
        "requested_credit_limit_cents payment_terms_days site_name "
        "site_address site_access_notes status opened_by opened_on "
        "approved_by approved_on approval_notes rejected_by rejected_on "
        "rejection_reason withdrawn_reason customer_id site_id activated_by "
        "activated_on notes created_at"
    ),
    "onboarding_checks": (
        "id case_id check_kind outcome detail evidence_ref checked_by checked_on created_at"
    ),
    "programmes": (
        "id reference customer_id title status starts_on target_end_on "
        "completed_on cancel_reason notes created_by created_at"
    ),
    "programme_phases": (
        "id programme_id name site_id planned_start_on duration_days "
        "planned_end_on actual_start_on actual_end_on status hire_id job_id "
        "notes created_by created_at"
    ),
    "programme_phase_dependencies": "phase_id depends_on_phase_id lag_days",
    "waiver_products": (
        "id code name rate_bp excess_cents cap_cents aggregate_cap_cents "
        "status notes created_by created_at"
    ),
    "hire_waivers": (
        "id reference hire_id product_id rate_bp excess_cents cap_cents "
        "aggregate_cap_cents hire_value_cents premium_cents status "
        "attached_by attached_on cancelled_by cancelled_on cancel_reason created_at"
    ),
    "waiver_claims": (
        "id reference hire_waiver_id claim_on damage_cents "
        "excess_applied_cents offset_cents customer_pays_cents description "
        "recorded_by created_at"
    ),
    "load_checks": (
        "id reference title design_id total_load_kg leg_count "
        "ground_bearing_kpa proposed_spreader_side_mm tie_duty_class "
        "tie_count facade_area_m2 wind_speed_ms solidity_bp leg_load_kg "
        "leg_load_kn required_spreader_area_m2 required_spreader_side_mm "
        "bearing_pressure_kpa utilisation_bp bearing_pass wind_pressure_pa "
        "wind_force_kn tie_allowable_kn required_ties tie_pass overall_pass "
        "checked_by checked_on notes created_at"
    ),
    "incident_investigations": (
        "id reference incident_id title status lead_investigator opened_by "
        "opened_on due_on root_cause_category root_cause_detail "
        "findings_summary concluded_by concluded_on signed_off_by "
        "signed_off_on signoff_notes cancelled_by cancelled_on "
        "cancel_reason notes created_at"
    ),
    "investigation_evidence": (
        "id investigation_id kind description reference_path collected_by collected_on created_at"
    ),
    "investigation_recommendations": (
        "id investigation_id description priority owner due_on status "
        "corrective_action_id actioned_by actioned_on rejected_by "
        "rejected_on reject_reason created_by created_at"
    ),
}

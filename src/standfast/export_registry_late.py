"""Late export entities: disposal, quality audits, onboarding.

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
}

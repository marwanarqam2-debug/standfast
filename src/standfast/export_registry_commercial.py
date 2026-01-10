"""Export entities for commercial: customers, hires, money, contracts.

Grouped by domain with :mod:`standfast.export_registry_operations`;
merged in :mod:`standfast.export_registry`. Entity -> columns in
export order as a space-separated string; the table name is the
entity name.
"""

from __future__ import annotations

ENTITY_SPEC_COMMERCIAL: dict[str, str] = {
    "customers": (
        "id name contact_name email phone address credit_limit_cents status "
        "payment_terms_days pricing_tier discount_basis_points price_list_id "
        "contact_channel notifications_opt_out created_at"
    ),
    "sites": ("id customer_id name address access_notes grid_x_metres grid_y_metres created_at"),
    "components": (
        "id sku name category description stock_total stock_damaged stock_lost "
        "stock_quarantined weekly_hire_rate_cents replacement_cost_cents "
        "weight_grams volume_litres status reorder_point expected_life_years created_at"
    ),
    "hires": (
        "id reference customer_id site_id contract_id status start_date "
        "expected_end_date actual_end_date deposit_cents notes created_by "
        "created_at"
    ),
    "hire_lines": (
        "id hire_id component_id sku quantity weekly_rate_cents returned_quantity "
        "damaged_quantity lost_quantity"
    ),
    "invoices": (
        "id reference customer_id hire_id contract_id status issued_on due_on "
        "payment_terms_days tax_rate_basis_points subtotal_cents tax_cents "
        "deposit_applied_cents total_cents notes void_reason voided_on created_by "
        "created_at"
    ),
    "invoice_lines": (
        "id invoice_id hire_line_id kind description quantity weeks "
        "unit_price_cents amount_cents created_at"
    ),
    "quotes": (
        "id reference customer_id site_id contract_id status valid_until "
        "hire_start_date hire_end_date hire_weeks deposit_cents "
        "tax_rate_basis_points subtotal_cents tax_cents total_cents design_json "
        "notes sent_on accepted_on rejected_on expired_on converted_on "
        "converted_hire_id created_by created_at"
    ),
    "quote_lines": (
        "id quote_id component_id kind sku description quantity weeks "
        "weekly_rate_cents amount_cents created_at"
    ),
    "price_lists": "id name status valid_from valid_to notes created_by created_at",
    "price_list_items": "id price_list_id component_id weekly_rate_cents updated_by updated_at",
    "duration_discounts": "id min_weeks discount_basis_points label created_by created_at",
    "notification_templates": (
        "id code channel subject body status created_by created_at updated_at"
    ),
    "notifications": (
        "id template_code channel customer_id recipient subject body "
        "variables_json status dedupe_key entity_type entity_id due_on created_by "
        "created_at rendered_at sent_at sent_by cancel_reason"
    ),
    "suppliers": (
        "id name contact_name email phone address payment_terms_days status notes created_at"
    ),
    "contracts": (
        "id reference customer_id title starts_on ends_on status "
        "committed_min_spend_cents committed_min_units price_list_id notes "
        "created_by created_at activated_by activated_at terminated_by "
        "terminated_at termination_reason"
    ),
    "contract_rebate_tiers": (
        "id contract_id threshold_cents rebate_basis_points created_by created_at"
    ),
    "call_off_orders": (
        "id reference contract_id status required_from required_to site_id "
        "hire_id notes created_by created_at placed_by placed_at fulfilled_by "
        "fulfilled_at cancel_reason"
    ),
    "call_off_lines": "id call_off_order_id component_id quantity",
    "contract_rebate_accruals": (
        "id contract_id period_start period_end spend_cents tier_threshold_cents "
        "rebate_basis_points rebate_cents status invoice_id credit_note_id "
        "created_by created_at credited_by credited_at"
    ),
    "assets": (
        "id reference kind name vehicle_id component_id quantity acquired_on "
        "cost_cents residual_cents life_months method reducing_balance_bp status "
        "notes created_by created_at disposed_on disposal_proceeds_cents "
        "disposal_gain_loss_cents disposal_reason disposed_by"
    ),
    "depreciation_entries": (
        "id asset_id period_month amount_cents book_value_cents created_by created_at"
    ),
    "insurance_policies": (
        "id reference kind insurer policy_number cover_limit_cents excess_cents "
        "premium_cents valid_from valid_to status notes created_by created_at "
        "cancelled_by cancelled_at cancel_reason"
    ),
    "insurance_claims": (
        "id reference policy_id incident_id hire_id job_id occurred_on "
        "notified_on description amount_claimed_cents excess_applied_cents "
        "amount_settled_cents status assessed_by assessed_at settled_on "
        "rejection_reason closed_on created_by created_at"
    ),
    "subcontractors": (
        "id reference name trade contact_name email phone day_rate_cents "
        "insurance_expires_on certification certification_expires_on status notes "
        "created_by created_at"
    ),
    "subcontractor_work_orders": (
        "id reference subcontractor_id job_id hire_id description "
        "agreed_price_cents scheduled_date status issued_by issued_at started_on "
        "completed_on signed_off_by signed_off_at cancel_reason"
    ),
    "subcontractor_invoices": (
        "id reference work_order_id subcontractor_id their_reference amount_cents "
        "received_on due_on status match_variance_cents dispute_reason "
        "approved_by approved_at paid_on rejection_reason created_by created_at"
    ),
    "cross_hire_orders": (
        "id reference supplier_name supplier_reference component_id quantity "
        "received_quantity returned_quantity written_off_quantity "
        "weekly_rate_cents hire_id period_from period_to status received_on "
        "returned_on cancel_reason notes created_by created_at"
    ),
    "budgets": (
        "id reference name start_month months status notes created_by created_at "
        "activated_by activated_at closed_by closed_at"
    ),
    "budget_lines": "id budget_id category month amount_cents notes created_by created_at",
    "budget_allocations": "budget_id yard_id allocation_bp",
    "job_cost_estimates": (
        "id hire_id job_id labour_cents transport_cents materials_cents "
        "other_cents notes created_by created_at updated_by updated_at"
    ),
    "tenders": (
        "id reference customer_id site_id title description deadline_date status "
        "estimated_value_cents win_probability_bp submitted_on decided_on "
        "loss_reason converted_quote_id notes created_by created_at updated_by "
        "updated_at"
    ),
    "tender_checklist_items": (
        "id tender_id criterion weight score notes scored_by scored_at created_by created_at"
    ),
    "hire_kit_applications": "id hire_id kit_id kit_quantity discount_bp created_by created_at",
    "quote_kit_applications": "id quote_id kit_id kit_quantity discount_bp created_by created_at",
    "credit_score_snapshots": (
        "id customer_id as_of score band timeliness_points overdue_points "
        "utilisation_points tenure_points volume_points issued_invoices "
        "settled_invoices overdue_invoices outstanding_cents credit_limit_cents "
        "recommended_limit_cents created_by created_at"
    ),
    "hp_agreements": (
        "id reference customer_id status start_on term_months deposit_cents "
        "cash_price_cents financed_cents interest_rate_bp total_interest_cents "
        "total_payable_cents instalment_cents notes activated_on completed_on "
        "settled_on settlement_cents rebate_cents defaulted_on default_reason "
        "repossessed_on repossession_reason cancelled_on cancel_reason created_by "
        "created_at"
    ),
    "hp_lines": (
        "id agreement_id component_id quantity unit_price_cents line_total_cents "
        "damaged_on_repossession created_by created_at"
    ),
    "hp_schedule": (
        "id agreement_id instalment_no due_on amount_cents principal_cents "
        "interest_cents balance_after_cents paid_cents"
    ),
    "hp_payments": (
        "id agreement_id kind paid_on amount_cents method reference_text notes "
        "created_by created_at"
    ),
    "intake_batches": (
        "id reference source_name format file_name file_sha256 order_count "
        "valid_count invalid_count duplicate_count created_by created_at"
    ),
    "intake_orders": (
        "id batch_id row_number idempotency_key kind customer_id customer_name "
        "site_id start_date end_date valid_until deposit_cents notes status "
        "errors_json payload_json hire_id quote_id reject_reason decided_by "
        "decided_at created_at"
    ),
    "intake_order_lines": "id order_id sku quantity weekly_rate_cents",
    "chart_of_accounts": (
        "id code name account_type normal_balance system_key status created_by "
        "created_at archived_by archived_at"
    ),
    "journal_periods": (
        "id period_month status locked_by locked_at lock_reason unlocked_by "
        "unlocked_at unlock_reason created_by created_at"
    ),
    "journal_entries": (
        "id reference entry_date source_type source_id source_key memo "
        "total_cents created_by created_at"
    ),
    "journal_lines": "id entry_id account_id debit_cents credit_cents memo",
    "deduction_rules": (
        "id code name kind rate_bp flat_cents cap_cents status created_by "
        "created_at archived_by archived_at"
    ),
    "pay_runs": (
        "id reference period_start period_end pay_date status gross_cents "
        "deductions_cents net_cents notes created_by created_at approved_by "
        "approved_at paid_by paid_at payment_method payment_reference "
        "cancelled_by cancelled_at cancel_reason"
    ),
    "pay_run_lines": "id pay_run_id member_id minutes gross_cents deductions_cents net_cents",
    "pay_run_line_deductions": (
        "id pay_run_line_id deduction_rule_id code name kind rate_bp flat_cents "
        "cap_cents amount_cents"
    ),
    "pay_run_timesheets": "id pay_run_id timesheet_id",
    "service_requests": (
        "id reference customer_id hire_id site_id kind priority status title "
        "description requested_on requested_by sla_due_on sla_days extend_to_date "
        "triaged_by triaged_at scheduled_job_id converted_hire_id completed_on "
        "completed_by outcome_notes cancelled_on cancel_reason rejected_on "
        "reject_reason created_by created_at"
    ),
    "portal_packs": (
        "id reference customer_id name sections cadence status next_due_on "
        "last_generated_on notes created_by created_at"
    ),
    "portal_pack_generations": (
        "id pack_id generated_on period_from period_to document_reference "
        "manifest_sha256 section_counts generated_by generated_at"
    ),
    "disputes": (
        "id reference customer_id invoice_id hire_id amount_cents reason status "
        "opened_on opened_by created_at resolved_on resolved_by resolution_notes "
        "credit_note_id"
    ),
    "dispute_evidence": "id dispute_id kind body recorded_by recorded_at",
    "subcontractor_rates": (
        "id subcontractor_id rate_kind description rate_cents valid_from valid_to "
        "status created_by created_at"
    ),
    "subcontractor_capacity": (
        "id subcontractor_id capacity_date crews_available notes recorded_by created_at updated_at"
    ),
    "subcontractor_defects": (
        "id subcontractor_id work_order_id severity description status raised_by "
        "raised_on resolved_by resolved_on resolution created_at"
    ),
    "onboarding_cases": (
        "id reference company_name contact_name email phone address "
        "requested_credit_limit_cents payment_terms_days site_name site_address "
        "site_access_notes status opened_by opened_on approved_by approved_on "
        "approval_notes rejected_by rejected_on rejection_reason withdrawn_reason "
        "customer_id site_id activated_by activated_on notes created_at"
    ),
    "onboarding_checks": (
        "id case_id check_kind outcome detail evidence_ref checked_by checked_on created_at"
    ),
    "waiver_products": (
        "id code name rate_bp excess_cents cap_cents aggregate_cap_cents status "
        "notes created_by created_at"
    ),
    "hire_waivers": (
        "id reference hire_id product_id rate_bp excess_cents cap_cents "
        "aggregate_cap_cents hire_value_cents premium_cents status attached_by "
        "attached_on cancelled_by cancelled_on cancel_reason created_at"
    ),
    "waiver_claims": (
        "id reference hire_waiver_id claim_on damage_cents excess_applied_cents "
        "offset_cents customer_pays_cents description recorded_by created_at"
    ),
    "approval_chains": (
        "id reference subject_kind subject_id subject_reference title "
        "amount_cents amount_bp status requested_by requested_on expires_on "
        "decided_on applied_by applied_on cancelled_by cancelled_on cancel_reason "
        "notes created_at"
    ),
    "approval_steps": (
        "id chain_id step_number required_role named_approver status decided_by "
        "decided_on decided_as_role delegated_from decision_notes created_at"
    ),
    "approval_delegations": (
        "id delegator delegate subject_kind starts_on ends_on reason created_by "
        "revoked_by revoked_on revoke_reason created_at"
    ),
}

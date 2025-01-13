"""The export entity registry: entities, columns, nesting.

One declarative spec: entity -> its columns in export order, as a
space-separated string. The table name is the entity name (true for
every entity; a future exception must extend the spec format, not
sneak in a second registry). Identifiers come only from this fixed
registry, never from input, so interpolating them into SQL is safe;
values are never interpolated at all. Adding an entity is one entry
here plus, when it nests under a parent, one ``NESTED`` entry.
"""

from __future__ import annotations

_ENTITY_SPEC: dict[str, str] = {
    "customers": (
        "id name contact_name email phone address credit_limit_cents status "
        "payment_terms_days pricing_tier discount_basis_points price_list_id "
        "contact_channel notifications_opt_out created_at"
    ),
    "sites": ("id customer_id name address access_notes grid_x_metres grid_y_metres created_at"),
    "components": (
        "id sku name category description stock_total stock_damaged stock_lost "
        "stock_quarantined "
        "weekly_hire_rate_cents replacement_cost_cents weight_grams volume_litres "
        "status reorder_point created_at"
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
    "crews": "id name status notes created_at",
    "crew_members": (
        "id crew_id name role phone active hourly_rate_cents overtime_multiplier_bp created_at"
    ),
    "vehicles": (
        "id registration kind capacity_kg status notes created_at payload_kg "
        "volume_litres odometer_km"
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
    "timesheets": (
        "id member_id week_start status created_by created_at submitted_by "
        "submitted_at approved_by approved_at rejected_by rejected_at "
        "rejection_reason paid_by paid_at"
    ),
    "timesheet_entries": (
        "id timesheet_id entry_date job_id minutes kind rate_cents_snapshot "
        "overtime_multiplier_bp_snapshot cost_cents notes created_at"
    ),
    "leave_records": (
        "id member_id kind starts_on ends_on status reason requested_by "
        "decided_by decided_at decision_reason created_at"
    ),
    "availability_exceptions": (
        "id member_id exception_date start_time end_time reason created_by created_at"
    ),
    "yards": "id name address status notes grid_x_metres grid_y_metres created_at",
    "yard_locations": "id yard_id code kind capacity_units status notes created_at",
    "component_locations": "id component_id location_id condition_pool quantity updated_at",
    "transfer_orders": (
        "id reference from_yard_id to_yard_id status notes created_by created_at "
        "dispatched_by dispatched_at received_by received_at cancel_reason"
    ),
    "transfer_order_lines": (
        "id transfer_order_id component_id source_location_id condition_pool "
        "quantity received_quantity variance_quantity variance_reason"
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
    "designs": (
        "id reference name kind spec_json result_json status revision "
        "parent_design_id customer_id site_id notes created_by created_at "
        "finalised_by finalised_at"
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
    "route_plans": (
        "id reference plan_date yard_id vehicle_id driver_member_id status "
        "start_time total_distance_metres estimated_drive_minutes "
        "estimated_service_minutes cancel_reason created_by created_at"
    ),
    "route_stops": (
        "id route_plan_id delivery_id sequence distance_from_previous_metres estimated_arrival_time"
    ),
    "fuel_logs": (
        "id vehicle_id logged_on odometer_km litres_millilitres cost_cents "
        "full_tank notes created_by created_at"
    ),
    "site_inductions": (
        "id site_id member_id inducted_on expires_on inducted_by reference "
        "revoked_on revoke_reason created_by created_at"
    ),
    "site_access_items": (
        "id site_id kind label reference holder_member_id issued_on due_back_on "
        "returned_on lost_on lost_reason notes created_by created_at"
    ),
    "toolbox_talks": "id site_id job_id held_on topic presenter notes created_by created_at",
    "toolbox_attendees": "talk_id member_id",
    "site_diary_entries": (
        "id site_id hire_id job_id entry_date category entry created_by created_at"
    ),
    "weather_delays": "id job_id delay_date condition lost_minutes notes recorded_by created_at",
    "snags": (
        "id reference hire_id site_id title description severity status raised_by "
        "raised_on due_on assigned_to rectified_by rectified_on "
        "rectification_notes verified_by verified_on reject_reason created_at"
    ),
    "kits": (
        "id code name description discount_bp status created_by created_at updated_by updated_at"
    ),
    "kit_items": "id kit_id component_id quantity created_by created_at",
    "hire_kit_applications": "id hire_id kit_id kit_quantity discount_bp created_by created_at",
    "quote_kit_applications": "id quote_id kit_id kit_quantity discount_bp created_by created_at",
    "tagged_units": (
        "id code serial component_id status yard_location_id hire_id "
        "last_scanned_at notes created_by created_at"
    ),
    "scan_events": ("id tagged_unit_id event hire_id yard_location_id notes created_by created_at"),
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
        "repossessed_on repossession_reason cancelled_on cancel_reason "
        "created_by created_at"
    ),
    "hp_lines": (
        "id agreement_id component_id quantity unit_price_cents "
        "line_total_cents damaged_on_repossession created_by created_at"
    ),
    "hp_schedule": (
        "id agreement_id instalment_no due_on amount_cents principal_cents "
        "interest_cents balance_after_cents paid_cents"
    ),
    "hp_payments": (
        "id agreement_id kind paid_on amount_cents method reference_text "
        "notes created_by created_at"
    ),
    "waste_streams": (
        "id code name category hazardous recyclable status notes created_by created_at"
    ),
    "waste_consignments": (
        "id reference stream_id yard_id incident_id carrier_name carrier_licence "
        "destination destination_type weight_grams consigned_on transfer_note_ref "
        "cost_cents status void_reason voided_on notes created_by created_at"
    ),
    "gate_movements": (
        "id yard_id kind subject_name company vehicle_id member_id delivery_id "
        "job_id site_id purpose host_name entered_at exited_at notes "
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
    "kpi_snapshots": "id as_of created_by created_at replaced_by replaced_at",
    "kpi_snapshot_values": "id snapshot_id kpi_key value numerator denominator unit",
    "kpi_thresholds": "kpi_key min_value max_value updated_by updated_at",
    "report_definitions": (
        "id name entity columns_json filters_json group_by aggregate_columns_json "
        "sort_by sort_direction row_limit version status created_by created_at "
        "updated_by updated_at"
    ),
    "report_definition_history": ("id definition_id version spec_json changed_by changed_at"),
    # Webhook subscriptions export the secret *reference* only; the
    # secret itself is never in the database to export.
    "webhook_subscriptions": (
        "id name url event_types_json secret_ref status max_attempts last_audit_id "
        "created_by created_at updated_by updated_at"
    ),
    "webhook_events": (
        "id subscription_id audit_id event_type entity_type entity_id payload_json "
        "status attempts next_attempt_at last_error created_at delivered_at"
    ),
    "webhook_attempts": (
        "id event_id attempt_number attempted_at outcome http_status error response_excerpt"
    ),
    "training_courses": (
        "id code title provider certification_type_id duration_minutes validity_months "
        "status notes created_by created_at"
    ),
    "training_sessions": (
        "id course_id starts_on start_time end_time location trainer capacity status "
        "cancel_reason completed_by completed_at notes created_by created_at"
    ),
    "training_bookings": (
        "id session_id member_id status result training_record_id certification_id "
        "booked_by booked_at decided_by decided_at cancel_reason"
    ),
    "compliance_obligations": (
        "id reference kind title owner due_on recurrence_months warning_days "
        "status source_type source_key entity_type entity_id "
        "parent_obligation_id notes created_by created_at completed_by "
        "completed_at completion_notes cancelled_by cancelled_at cancel_reason"
    ),
    "chart_of_accounts": (
        "id code name account_type normal_balance system_key status "
        "created_by created_at archived_by archived_at"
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
    "pay_run_lines": ("id pay_run_id member_id minutes gross_cents deductions_cents net_cents"),
    "pay_run_line_deductions": (
        "id pay_run_line_id deduction_rule_id code name kind rate_bp "
        "flat_cents cap_cents amount_cents"
    ),
    "pay_run_timesheets": "id pay_run_id timesheet_id",
    "erection_plans": (
        "id reference name design_id hire_id site_id crew_id status "
        "planned_start planned_end actual_start actual_end notes created_by "
        "created_at completed_by completed_at cancelled_by cancelled_at "
        "cancel_reason"
    ),
    "erection_steps": (
        "id plan_id sequence title kind planned_start planned_end "
        "actual_start actual_end weight_bp status hold_point inspection_id "
        "signoff_by signoff_at crew_id kit_id delay_reason skip_reason notes "
        "created_by created_at"
    ),
    "test_regimes": (
        "id code name component_id category kind method interval_days "
        "sample_bp status notes created_by created_at retired_by retired_at"
    ),
    "component_tests": (
        "id reference component_id regime_id kind method tested_on source_pool "
        "quantity_tested quantity_passed quantity_failed tester notes "
        "created_by created_at"
    ),
    "vehicle_inspections": (
        "id reference vehicle_id inspected_on inspector odometer_km result "
        "notes created_by created_at"
    ),
    "vehicle_defects": (
        "id inspection_id vehicle_id item severity description status "
        "maintenance_schedule_id rectified_on rectified_by rectification_notes "
        "created_by created_at"
    ),
    "driver_licences": (
        "id member_id category licence_number issued_on expires_on status "
        "notes created_by created_at revoked_by revoked_at revoke_reason"
    ),
    "service_requests": (
        "id reference customer_id hire_id site_id kind priority status title "
        "description requested_on requested_by sla_due_on sla_days "
        "extend_to_date triaged_by triaged_at scheduled_job_id "
        "converted_hire_id completed_on completed_by outcome_notes "
        "cancelled_on cancel_reason rejected_on reject_reason created_by "
        "created_at"
    ),
    "simulation_scenarios": (
        "id reference name status price_change_bp demand_change_bp "
        "horizon_weeks history_weeks notes created_by created_at"
    ),
    "simulation_purchases": ("id scenario_id component_id quantity unit_cost_cents created_at"),
    "simulation_runs": ("id scenario_id as_of result_json created_by created_at"),
    "optimisation_runs": (
        "id reference status as_of service_level_bp review_days history_weeks "
        "default_lead_days total_capital_cents notes created_by created_at "
        "applied_by applied_at"
    ),
    "optimisation_lines": (
        "id run_id component_id supplier_id lead_days lead_source "
        "mean_weekly_demand demand_variance safety_stock cycle_stock "
        "recommended_fleet serviceable_on_hand committed_demand available "
        "on_order position reorder_quantity unit_cost_cents cost_source "
        "capital_cents purchase_order_id"
    ),
    "checklist_templates": (
        "id code name status notes created_by created_at retired_by retired_at"
    ),
    "checklist_items": "id template_id sequence prompt severity guidance created_at",
    "checklist_inspections": (
        "id reference template_id hire_id status inspector started_on "
        "completed_on inspection_id result notes created_by created_at"
    ),
    "checklist_results": (
        "id checklist_inspection_id item_id outcome photo_path notes defect_id "
        "recorded_by recorded_at"
    ),
    "portal_packs": (
        "id reference customer_id name sections cadence status next_due_on "
        "last_generated_on notes created_by created_at"
    ),
    "portal_pack_generations": (
        "id pack_id generated_on period_from period_to document_reference "
        "manifest_sha256 section_counts generated_by generated_at"
    ),
    "scaffold_tags": (
        "id reference hire_id site_id label status current_kind current_reason "
        "issued_on issued_by retired_on retired_by retire_reason created_at"
    ),
    "scaffold_tag_history": "id tag_id kind reason assessed_on assessed_by created_at",
    "capacity_plans": (
        "id reference name status as_of horizon_weeks growth_bp notes "
        "created_by created_at applied_by applied_at"
    ),
    "capacity_plan_lines": (
        "id plan_id yard_id location_id capacity_units current_units "
        "projected_units overflow_units utilisation_bp"
    ),
    "disputes": (
        "id reference customer_id invoice_id hire_id amount_cents reason "
        "status opened_on opened_by created_at resolved_on resolved_by "
        "resolution_notes credit_note_id"
    ),
    "dispute_evidence": "id dispute_id kind body recorded_by recorded_at",
}

# entity -> (table, columns in export order)
ENTITY_COLUMNS: dict[str, tuple[str, tuple[str, ...]]] = {
    entity: (entity, tuple(columns.split())) for entity, columns in _ENTITY_SPEC.items()
}

EXPORT_ENTITIES: tuple[str, ...] = tuple(ENTITY_COLUMNS)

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
}

TOP_LEVEL_ENTITIES: tuple[str, ...] = tuple(
    entity for entity in EXPORT_ENTITIES if entity not in {child for child, _, _ in NESTED.values()}
)

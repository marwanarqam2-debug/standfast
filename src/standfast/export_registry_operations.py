"""Export entities for operations: stock, yards, safety, delivery.

Grouped by domain with :mod:`standfast.export_registry_commercial`;
merged in :mod:`standfast.export_registry`. Entity -> columns in
export order as a space-separated string; the table name is the
entity name.
"""

from __future__ import annotations

ENTITY_SPEC_OPERATIONS: dict[str, str] = {
    "crews": "id name status notes created_at",
    "crew_members": (
        "id crew_id name role phone active hourly_rate_cents overtime_multiplier_bp created_at"
    ),
    "vehicles": (
        "id registration kind capacity_kg status notes created_at payload_kg "
        "volume_litres odometer_km"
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
    "designs": (
        "id reference name kind spec_json result_json status revision "
        "parent_design_id customer_id site_id notes created_by created_at "
        "finalised_by finalised_at"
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
    "tagged_units": (
        "id code serial component_id status yard_location_id hire_id "
        "last_scanned_at notes created_by created_at"
    ),
    "scan_events": ("id tagged_unit_id event hire_id yard_location_id notes created_by created_at"),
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
        "job_id site_id purpose host_name entered_at exited_at notes created_by "
        "created_at"
    ),
    "kpi_snapshots": "id as_of created_by created_at replaced_by replaced_at",
    "kpi_snapshot_values": "id snapshot_id kpi_key value numerator denominator unit",
    "kpi_thresholds": "kpi_key min_value max_value updated_by updated_at",
    "report_definitions": (
        "id name entity columns_json filters_json group_by aggregate_columns_json "
        "sort_by sort_direction row_limit version status created_by created_at "
        "updated_by updated_at"
    ),
    "report_definition_history": "id definition_id version spec_json changed_by changed_at",
    "webhook_subscriptions": (
        "id name url event_types_json secret_ref status max_attempts "
        "last_audit_id created_by created_at updated_by updated_at"
    ),
    "webhook_events": (
        "id subscription_id audit_id event_type entity_type entity_id "
        "payload_json status attempts next_attempt_at last_error created_at "
        "delivered_at"
    ),
    "webhook_attempts": (
        "id event_id attempt_number attempted_at outcome http_status error response_excerpt"
    ),
    "training_courses": (
        "id code title provider certification_type_id duration_minutes "
        "validity_months status notes created_by created_at"
    ),
    "training_sessions": (
        "id course_id starts_on start_time end_time location trainer capacity "
        "status cancel_reason completed_by completed_at notes created_by "
        "created_at"
    ),
    "training_bookings": (
        "id session_id member_id status result training_record_id "
        "certification_id booked_by booked_at decided_by decided_at cancel_reason"
    ),
    "compliance_obligations": (
        "id reference kind title owner due_on recurrence_months warning_days "
        "status source_type source_key entity_type entity_id parent_obligation_id "
        "notes created_by created_at completed_by completed_at completion_notes "
        "cancelled_by cancelled_at cancel_reason"
    ),
    "erection_plans": (
        "id reference name design_id hire_id site_id crew_id status planned_start "
        "planned_end actual_start actual_end notes created_by created_at "
        "completed_by completed_at cancelled_by cancelled_at cancel_reason"
    ),
    "erection_steps": (
        "id plan_id sequence title kind planned_start planned_end actual_start "
        "actual_end weight_bp status hold_point inspection_id signoff_by "
        "signoff_at crew_id kit_id delay_reason skip_reason notes created_by "
        "created_at"
    ),
    "test_regimes": (
        "id code name component_id category kind method interval_days sample_bp "
        "status notes created_by created_at retired_by retired_at"
    ),
    "component_tests": (
        "id reference component_id regime_id kind method tested_on source_pool "
        "quantity_tested quantity_passed quantity_failed tester notes created_by "
        "created_at"
    ),
    "vehicle_inspections": (
        "id reference vehicle_id inspected_on inspector odometer_km result notes "
        "created_by created_at"
    ),
    "vehicle_defects": (
        "id inspection_id vehicle_id item severity description status "
        "maintenance_schedule_id rectified_on rectified_by rectification_notes "
        "created_by created_at"
    ),
    "driver_licences": (
        "id member_id category licence_number issued_on expires_on status notes "
        "created_by created_at revoked_by revoked_at revoke_reason"
    ),
    "simulation_scenarios": (
        "id reference name status price_change_bp demand_change_bp horizon_weeks "
        "history_weeks notes created_by created_at"
    ),
    "simulation_purchases": "id scenario_id component_id quantity unit_cost_cents created_at",
    "simulation_runs": "id scenario_id as_of result_json created_by created_at",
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
    "scaffold_tags": (
        "id reference hire_id site_id label status current_kind current_reason "
        "issued_on issued_by retired_on retired_by retire_reason created_at"
    ),
    "scaffold_tag_history": "id tag_id kind reason assessed_on assessed_by created_at",
    "capacity_plans": (
        "id reference name status as_of horizon_weeks growth_bp notes created_by "
        "created_at applied_by applied_at"
    ),
    "capacity_plan_lines": (
        "id plan_id yard_id location_id capacity_units current_units "
        "projected_units overflow_units utilisation_bp"
    ),
    "weather_records": (
        "id reference kind site_id valid_date condition wind_kmh gust_kmh rain_mm "
        "temperature_c status source notes recorded_by created_at"
    ),
    "disposal_lots": (
        "id reference title status reserve_cents opens_on closes_on created_by "
        "created_at awarded_bid_id awarded_by awarded_on proceeds_cents "
        "book_value_cents cost_cents accumulated_cents gain_loss_cents settled_on "
        "settled_by payment_reference cancel_reason notes"
    ),
    "disposal_lot_items": (
        "id lot_id asset_id component_id quantity description book_value_cents "
        "cost_cents accumulated_cents allocated_proceeds_cents created_at"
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
        "id finding_id description owner due_on status completed_by completed_on "
        "completion_note verified_by verified_on verification_note cancel_reason "
        "created_by created_at"
    ),
    "programmes": (
        "id reference customer_id title status starts_on target_end_on "
        "completed_on cancel_reason notes created_by created_at"
    ),
    "programme_phases": (
        "id programme_id name site_id planned_start_on duration_days "
        "planned_end_on actual_start_on actual_end_on status hire_id job_id notes "
        "created_by created_at"
    ),
    "programme_phase_dependencies": "phase_id depends_on_phase_id lag_days",
    "load_checks": (
        "id reference title design_id total_load_kg leg_count ground_bearing_kpa "
        "proposed_spreader_side_mm tie_duty_class tie_count facade_area_m2 "
        "wind_speed_ms solidity_bp leg_load_kg leg_load_kn "
        "required_spreader_area_m2 required_spreader_side_mm bearing_pressure_kpa "
        "utilisation_bp bearing_pass wind_pressure_pa wind_force_kn "
        "tie_allowable_kn required_ties tie_pass overall_pass checked_by "
        "checked_on notes created_at"
    ),
    "incident_investigations": (
        "id reference incident_id title status lead_investigator opened_by "
        "opened_on due_on root_cause_category root_cause_detail findings_summary "
        "concluded_by concluded_on signed_off_by signed_off_on signoff_notes "
        "cancelled_by cancelled_on cancel_reason notes created_at"
    ),
    "investigation_evidence": (
        "id investigation_id kind description reference_path collected_by collected_on created_at"
    ),
    "investigation_recommendations": (
        "id investigation_id description priority owner due_on status "
        "corrective_action_id actioned_by actioned_on rejected_by rejected_on "
        "reject_reason created_by created_at"
    ),
    "data_quality_rules": (
        "id reference code name check_kind severity threshold_days enabled "
        "description created_by created_at"
    ),
    "data_quality_runs": (
        "id reference run_on actor rules_evaluated violation_count critical_count "
        "error_count warning_count info_count created_at"
    ),
    "data_quality_violations": (
        "id run_id rule_id entity_kind entity_id entity_reference severity detail "
        "observed_value created_at"
    ),
    "roster_periods": (
        "id reference name starts_on ends_on status created_by published_by "
        "published_on archived_by archived_on notes created_at"
    ),
    "shift_patterns": (
        "id code name start_time end_time break_minutes status created_by created_at"
    ),
    "roster_assignments": (
        "id period_id member_id pattern_id work_date kind notes created_by created_at"
    ),
    "component_lifecycle_events": (
        "id component_id kind quantity occurred_on unit_cost_cents supplier_name "
        "notes created_by created_at"
    ),
    "competency_requirements": ("id role course_id required_level notes created_by created_at"),
    "competency_assessments": (
        "id member_id course_id level assessed_on expires_on assessor evidence "
        "created_by created_at"
    ),
    "yard_audits": (
        "id reference yard_id auditor scheduled_on status started_on started_by "
        "completed_on completed_by score_bp cancel_reason notes created_by created_at"
    ),
    "yard_audit_items": (
        "id audit_id area check_text severity outcome hazard action_owner "
        "action_due_on action_status action_completed_by action_completed_on "
        "action_verified_by action_verified_on notes created_by created_at"
    ),
    "portal_access_grants": (
        "id reference customer_id contact_name contact_email sections status "
        "valid_from valid_to notes granted_by created_at revoked_by revoked_on "
        "revoke_reason"
    ),
    "portal_access_log": (
        "id grant_id pack_id generation_id action outcome sections detail "
        "recorded_on recorded_by recorded_at"
    ),
    "vehicle_pings": (
        "id vehicle_id recorded_at odometer_km latitude_e6 longitude_e6 "
        "speed_kmh_x10 ignition source notes created_by created_at"
    ),
    "design_templates": (
        "id reference name source_design_id kind spec_json status notes "
        "created_by created_at archived_by archived_at"
    ),
    "design_template_uses": ("id template_id design_id overrides_json used_by used_at"),
    "hire_extension_requests": (
        "id reference hire_id requested_by recorded_by requested_on "
        "current_expected_end requested_end expires_on reason status extra_weeks "
        "weekly_total_cents extension_charge_cents reresolved_weekly_total_cents "
        "rate_variance_bp credit_ok stock_ok decided_by decided_on decision_reason "
        "applied_by applied_on notes created_at"
    ),
    "pricing_experiments": (
        "id reference name hypothesis status control_price_list_id "
        "variant_price_list_id allocation_bp salt starts_on ends_on created_by "
        "started_by started_on concluded_by concluded_on decision conclusion "
        "applied_by applied_on applied_customer_count cancelled_by cancelled_on "
        "cancel_reason notes created_at"
    ),
    "pricing_experiment_assignments": (
        "id experiment_id customer_id arm bucket_bp assigned_by assigned_on created_at"
    ),
    "pricing_experiment_outcomes": (
        "id experiment_id customer_id arm hire_id revenue_cents recorded_by "
        "recorded_on notes created_at"
    ),
    "dismantle_plans": (
        "id reference name hire_id erection_plan_id site_id crew_id vehicle_id "
        "status planned_start planned_end actual_start actual_end created_by "
        "completed_by completed_at cancelled_by cancelled_at cancel_reason "
        "notes created_at"
    ),
    "dismantle_steps": (
        "id plan_id sequence kind title weight_bp planned_start planned_end "
        "status actual_start actual_end delay_reason skip_reason created_at"
    ),
    "dismantle_recovery_lines": (
        "id plan_id component_id issued_quantity forecast_quantity "
        "recovered_quantity damaged_quantity lost_quantity recorded_by "
        "recorded_on notes created_at"
    ),
    "insurance_renewal_cases": (
        "id reference policy_id status opened_on opened_by due_on "
        "accepted_quote_id successor_policy_id decided_on decided_by "
        "decision_reason notes created_at"
    ),
    "insurance_renewal_quotes": (
        "id case_id insurer policy_number cover_limit_cents excess_cents "
        "premium_cents valid_from valid_to received_on recorded_by notes created_at"
    ),
    "customer_health_snapshots": (
        "id customer_id as_of score_bp band payment_bp disputes_bp "
        "utilisation_bp tenure_bp created_by created_at"
    ),
    "handover_certificates": (
        "id reference hire_id tag_id inspection_id status tag_kind "
        "inspection_result issued_on issued_by issuer_name issuer_role "
        "receiver_name receiver_role accepted_on expires_on revoked_on "
        "revoked_by revoke_reason notes created_by created_at"
    ),
    "supplier_review_cases": (
        "id reference supplier_id status opened_on opened_by score_bp "
        "decision decided_on decided_by decision_reason notes created_at"
    ),
    "welfare_checks": (
        "id reference member_id status period_start period_end worked_minutes "
        "overtime_minutes travel_minutes days_worked rest_days "
        "longest_streak_days fatigue_band findings checked_by checked_on "
        "completed_by completed_on cancel_reason notes created_at"
    ),
    "welfare_actions": (
        "id welfare_check_id kind description owner due_on status created_by "
        "created_at completed_by completed_on evidence cancel_reason"
    ),
    "near_miss_log": (
        "id reference occurred_on site_id member_id welfare_check_id category "
        "severity description immediate_action status reported_by reviewed_by "
        "reviewed_on review_notes created_at"
    ),
    "design_checks": (
        "id reference design_id status designer checker requested_by "
        "requested_on verdict summary decided_on cancel_reason notes created_at"
    ),
    "design_check_findings": (
        "id design_check_id severity category description status raised_by "
        "created_at resolved_by resolved_on resolution"
    ),
    "slotting_plans": (
        "id reference yard_id status window_days as_of created_by created_at "
        "applied_by applied_on notes"
    ),
    "slotting_plan_lines": (
        "id slotting_plan_id component_id from_location_id to_location_id "
        "quantity pick_events pick_quantity velocity_bp transfer_order_id"
    ),
}

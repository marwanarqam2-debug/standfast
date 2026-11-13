"""Default notification template catalogue.

Data only: the (code, channel, subject, body) rows installed by
:func:`standfast.notification_templates.install_default_templates`.
Kept apart from the template service so the catalogue can grow
without pushing the service module past its size cap.
"""

from __future__ import annotations


def _email(code: str, subject: str, body: str) -> tuple[str, str, str, str]:
    return (code, "email", subject, body)


DEFAULT_TEMPLATES: tuple[tuple[str, str, str, str], ...] = (
    _email(
        "invoice_issued",
        "Invoice {invoice_reference} from {company_name}",
        "Dear {customer_name},\n\nInvoice {invoice_reference} for {total} is due "
        "on {due_on}.\n\nThank you,\n{company_name}",
    ),
    _email(
        "invoice_overdue",
        "Overdue: invoice {invoice_reference}",
        "Dear {customer_name},\n\nInvoice {invoice_reference} was due on {due_on} "
        "and {balance} remains outstanding. Please arrange payment or contact "
        "us.\n\n{company_name}",
    ),
    _email(
        "inspection_due",
        "Scaffold inspection due for hire {hire_reference}",
        "Dear {customer_name},\n\nThe next statutory inspection for hire "
        "{hire_reference} is due on {next_due_date}.\n\n{company_name}",
    ),
    _email(
        "quote_expiring",
        "Quote {quote_reference} expires {valid_until}",
        "Dear {customer_name},\n\nQuote {quote_reference} is valid until "
        "{valid_until}.\n\n{company_name}",
    ),
    _email(
        "timesheet_overdue",
        "Timesheet {timesheet_id} for {member_name} is {status}",
        "Timesheet {timesheet_id} for {member_name} (week {week_start}) is "
        "still {status}. Please chase it.\n\n{company_name}",
    ),
    _email(
        "transfer_ageing",
        "Transfer {transfer_reference} still in transit",
        "Transfer {transfer_reference} from {from_yard} to {to_yard} has "
        "{in_transit_units} units in transit since {dispatched_at}. Please "
        "chase it.\n\n{company_name}",
    ),
    _email(
        "contract_expiring",
        "Framework contract {contract_reference} ends {ends_on}",
        "Dear {customer_name},\n\nYour framework contract {contract_reference} "
        "({contract_title}) ends on {ends_on}. Please contact us to discuss "
        "renewal.\n\n{company_name}",
    ),
    _email(
        "policy_expiring",
        "Insurance policy {policy_reference} ({policy_kind}) ends {valid_to}",
        "Policy {policy_reference} with {insurer} ({policy_kind} cover) ends on "
        "{valid_to}. Arrange renewal so cover does not lapse.\n\n{company_name}",
    ),
    _email(
        "subcontractor_insurance_expiring",
        "Subcontractor {subcontractor_reference} insurance ends {insurance_expires_on}",
        "{subcontractor_name} ({trade}) insurance ends on "
        "{insurance_expires_on}. New work orders are blocked beyond that date "
        "until renewed evidence is recorded.\n\n{company_name}",
    ),
    _email(
        "cross_hire_overdue",
        "Cross-hire {cross_hire_reference} overdue since {period_to}",
        "Cross-hire {cross_hire_reference} from {supplier_name} still has "
        "{units_on_hand} unit(s) of {sku} on hand past {period_to}, accruing at "
        "the weekly rate. Return or extend it.\n\n{company_name}",
    ),
    _email(
        "delivery_scheduled",
        "{kind} {delivery_reference} scheduled {scheduled_date}",
        "Dear {customer_name},\n\nYour {kind} {delivery_reference} is scheduled "
        "for {scheduled_date} between {window_start} and "
        "{window_end}.\n\n{company_name}",
    ),
    _email(
        "tender_deadline",
        "Tender {tender_reference} deadline {deadline_date}",
        "Tender {tender_reference} ({tender_title}) for {customer_name} is "
        "{status} with a deadline of {deadline_date}. Submit, decide or "
        "withdraw it before the deadline passes.\n\n{company_name}",
    ),
    _email(
        "credit_watchlist",
        "Credit watch: {customer_name} score {score} ({band})",
        "{customer_name} is on the credit watchlist ({reasons}). Score {score} "
        "({band}), outstanding {outstanding}, recommended limit "
        "{recommended_limit}. Review before reserving further "
        "hires.\n\n{company_name}",
    ),
    _email(
        "hp_arrears",
        "Hire-purchase {agreement_reference}: instalments overdue",
        "Dear {customer_name},\n\nHire-purchase agreement {agreement_reference} "
        "has {overdue_instalments} overdue instalment(s) totalling {arrears}. "
        "Please arrange payment or contact us.\n\n{company_name}",
    ),
    _email(
        "webhook_dead_letter",
        "Webhook {subscription_name} dead-lettered event {event_id}",
        "Webhook subscription {subscription_name} exhausted its attempts "
        "delivering {event_type} (event {event_id}). Last error: {last_error}. "
        "Inspect the outbox, fix the receiver, then retry or cancel the "
        "event.\n\n{company_name}",
    ),
    _email(
        "training_session_reminder",
        "Training {course_code} on {starts_on}: {booked_count} booked",
        "Training session {course_title} ({course_code}) runs on {starts_on} "
        "{start_time}-{end_time} at {location} with {booked_count} booked and "
        "{waitlist_count} waitlisted. Confirm the trainer and "
        "room.\n\n{company_name}",
    ),
    _email(
        "compliance_due",
        "Compliance {obligation_reference} {state}: {obligation_title}",
        "Compliance obligation {obligation_reference} ({obligation_kind}) "
        "{obligation_title} owned by {owner} is {state}, due {due_on}. "
        "Complete it or record why it slips.\n\n{company_name}",
    ),
    _email(
        "payroll_due",
        "Pay run {pay_run_reference} is {status}, pay date {pay_date}",
        "Pay run {pay_run_reference} for {period_start} to {period_end} is "
        "{status} with net pay {net_pay} due {pay_date}. Approve and pay it, "
        "or cancel it with a reason.\n\n{company_name}",
    ),
    _email(
        "erection_step_due",
        "Erection {plan_reference} step {sequence} {state}: {step_title}",
        "Erection plan {plan_reference} ({plan_name}) step {sequence} "
        "{step_title} is {state}, planned to end {planned_end}. "
        "{hold_point_note}Progress the step or record the delay."
        "\n\n{company_name}",
    ),
    _email(
        "component_test_due",
        "Component test {state}: {sku} under regime {regime_code}",
        "{sku} is {state} for a {test_kind} test under regime {regime_code} "
        "({method}, every {interval_days} days); next due {next_due_on}. "
        "Batch-test the yard pool or retire the regime.\n\n{company_name}",
    ),
    _email(
        "driver_licence_expiring",
        "Driver licence {state}: {member_name} category {category} ends {expires_on}",
        "{member_name}'s category {category} licence {licence_number} is "
        "{state}, expiring {expires_on}. Renew it before they are rostered "
        "to drive beyond that date.\n\n{company_name}",
    ),
    _email(
        "service_request_sla",
        "Service request {request_reference} {state}: {request_title}",
        "Request {request_reference} ({request_kind}, {priority}) from "
        "{customer_name} is {state}; SLA due {sla_due_on}. Triage, convert "
        "or complete it.\n\n{company_name}",
    ),
    _email(
        "tagged_missing",
        "Tagged unit {tag_code} missing from hire {hire_reference}",
        "Tagged unit {tag_code} ({sku}) was scanned out on hire "
        "{hire_reference}, expected back {expected_end_date}, and is still out. "
        "Chase the return or record the loss.\n\n{company_name}",
    ),
    _email(
        "segregation_finding",
        "Segregation finding: {entity_type} {entity_key} by {actor}",
        "Actor {actor} performed both {first_action} and {second_action} "
        "on {entity_type} {entity_key}. {reading}. Review the audit "
        "trail (audit segregation) and record the outcome.\n\n{company_name}",
    ),
    _email(
        "dormant_actor",
        "Dormant actor {actor}: no mutation since {last_seen}",
        "Actor {actor} has made no mutation since {last_seen} "
        "({mutations} recorded). Confirm the account is still needed; "
        "actor names are attribution, not authentication, so a dormant "
        "name still appearing would be a finding.\n\n{company_name}",
    ),
    _email(
        "portal_pack_due",
        "Portal pack {pack_reference} due for {customer_name}",
        "Pack {pack_reference} ({pack_name}) for {customer_name} was due "
        "on {next_due_on}. Generate it with 'portal generate'; generation "
        "is record-only and sends nothing.\n\n{company_name}",
    ),
    _email(
        "tag_red",
        "RED scaffold tag {tag_reference} on hire {hire_reference}",
        "Tag {tag_reference} ({tag_label}) on hire {hire_reference} is red: "
        "{reason}. The scaffold is do-not-use until a reassessment clears "
        "it.\n\n{company_name}",
    ),
    _email(
        "capacity_overflow",
        "Capacity plan {plan_reference} projects overflow",
        "Draft capacity plan {plan_reference} ({plan_name}) projects "
        "{overflow_units} units of overflow. Review its rebalancing "
        "suggestions or archive it.\n\n{company_name}",
    ),
    _email(
        "dispute_ageing",
        "Dispute {dispute_reference} open {age_days} days",
        "Dispute {dispute_reference} for {customer_name} ({amount}) opened "
        "on {opened_on} is still unresolved after {age_days} days. Dunning "
        "for its invoice is paused while it is open.\n\n{company_name}",
    ),
    _email(
        "weather_risk",
        "Weather risk: job {job_reference} on {scheduled_date}",
        "Job {job_reference} ({job_kind}) scheduled {scheduled_date} is "
        "at weather risk: {breaches}. Forecast {forecast_reference}. "
        "Postpone or record why the work proceeds.\n\n{company_name}",
    ),
    _email(
        "subcontractor_overcommit",
        "Subcontractor overcommitted: {subcontractor_name} on {capacity_date}",
        "{subcontractor_name} stated {crews_available} crew(s) for "
        "{capacity_date} but {work_orders} work order(s) are issued "
        "that date. Reassign work or restate capacity.\n\n{company_name}",
    ),
    _email(
        "disposal_closing",
        "Disposal lot {lot_reference} closes {closes_on}",
        "Lot {lot_reference} ({lot_title}) closes {closes_on}; highest "
        "bid {highest_bid} against reserve {reserve}. Award, close "
        "unsold or relist once bidding ends.\n\n{company_name}",
    ),
    _email(
        "corrective_action_overdue",
        "Corrective action overdue: finding {finding_reference}",
        "Finding {finding_reference} ({severity}) from audit "
        "{audit_reference} has a corrective action owned by {owner} "
        "that was due {due_on} and is {days_overdue} day(s) overdue. "
        "Complete it or record why it slips.\n\n{company_name}",
    ),
    _email(
        "onboarding_stale",
        "Onboarding case {case_reference} open {age_days} days",
        "Case {case_reference} for {company_name} opened on "
        "{opened_on} is still live after {age_days} days. Finish "
        "the checks, approve or reject it, or withdraw it.\n\n"
        "{company_name}",
    ),
    _email(
        "programme_phase_late",
        "Programme {programme_reference} phase late: {phase_name}",
        "Phase {phase_name} of programme {programme_reference} was "
        "planned to finish {planned_end_on} and is {days_late} day(s) "
        "late. Reschedule it, start it, or record the slippage."
        "\n\n{company_name}",
    ),
    _email(
        "waiver_aggregate_exhausted",
        "Waiver {waiver_reference} aggregate cover exhausted",
        "Waiver {waiver_reference} on hire {hire_reference} has "
        "offset {offset_total} against an aggregate cap of "
        "{aggregate_cap}. Further damage is the customer's in full."
        "\n\n{company_name}",
    ),
    _email(
        "load_check_failed",
        "Load check {check_reference} failed: {title}",
        "Load check {check_reference} ({title}) recorded on "
        "{checked_on} did not pass. Review the bearing and tie "
        "figures before erection. Estimating aid only -- not "
        "structural certification.\n\n{company_name}",
    ),
    _email(
        "investigation_overdue",
        "Investigation {investigation_reference} overdue: {title}",
        "Investigation {investigation_reference} ({title}) into incident "
        "{incident_reference}, led by {lead_investigator}, was due "
        "{due_on} and is {days_overdue} day(s) overdue. Conclude it, "
        "sign it off, or record why it slips.\n\n{company_name}",
    ),
    _email(
        "recommendation_undecided",
        "Recommendation undecided: investigation {investigation_reference}",
        "A {priority} recommendation from investigation "
        "{investigation_reference} owned by {owner} was due {due_on} "
        "and is {days_overdue} day(s) overdue: {description}. Action "
        "it into a corrective action or reject it with a reason."
        "\n\n{company_name}",
    ),
    _email(
        "checklist_stale",
        "Checklist {checklist_reference} still in progress",
        "Checklist {checklist_reference} for hire {hire_reference} was "
        "started by {inspector} on {started_on} and is still in progress. "
        "Complete or abandon it so the inspection record is whole."
        "\n\n{company_name}",
    ),
    _email(
        "approval_expiring",
        "Approval {chain_reference} expiring: {title}",
        "Approval chain {chain_reference} ({title}) for {subject_kind} "
        "{subject_reference}, requested by {requested_by}, expires "
        "{expires_on} ({days_to_expiry} day(s) left) and is still "
        "pending. Decide it or let it lapse deliberately."
        "\n\n{company_name}",
    ),
    _email(
        "data_quality_violations",
        "Data quality run {run_reference}: {violation_count} violation(s)",
        "Data quality run {run_reference} on {run_on} evaluated "
        "{rules_evaluated} rule(s) and found {violation_count} "
        "violation(s): {critical_count} critical, {error_count} error, "
        "{warning_count} warning, {info_count} info. Review the "
        "stored violations and fix the records, not the rules."
        "\n\n{company_name}",
    ),
    _email(
        "lifecycle_replacement_due",
        "Replacement due: {sku} ({life_status})",
        "Component line {sku} ({name}) is {life_status}: in service "
        "since {in_service_since}, expected life {expected_life_years} "
        "year(s), end of expected life {end_of_expected_life}, "
        "{in_service_quantity} unit(s) in service. Plan replacement "
        "capital or record why the line runs on."
        "\n\n{company_name}",
    ),
    _email(
        "competency_expiry",
        "Competency expiring: {member_name} {course_code}",
        "{member_name} ({role}) holds {course_code} at level "
        "{held_level_name}; the assessment expires {expires_on} "
        "({days_to_expiry} day(s) left) and expiry opens a gap "
        "against the required level {required_level_name}. Book "
        "reassessment before it lapses."
        "\n\n{company_name}",
    ),
    _email(
        "yard_audit_action_overdue",
        "Yard audit action overdue: {audit_reference} {area}",
        "Action from yard audit {audit_reference} ({yard_name}), "
        "area {area}, severity {severity}, owned by {action_owner}, "
        "was due {action_due_on} and is {days_overdue} day(s) "
        "overdue. Complete it so someone else can verify."
        "\n\n{company_name}",
    ),
    _email(
        "portal_grant_expiring",
        "Portal grant expiring: {grant_reference} {contact_name}",
        "Portal access grant {grant_reference} for {contact_name} "
        "({contact_email}) at {customer_name} covers {sections} and "
        "expires {valid_to} ({days_remaining} day(s) left). Renew it "
        "deliberately or let it lapse; access is never extended "
        "silently."
        "\n\n{company_name}",
    ),
    _email(
        "extension_request_pending",
        "Extension request pending: {extension_reference} {hire_reference}",
        "Extension request {extension_reference} for hire "
        "{hire_reference} ({customer_name}), asked by {requested_by}, "
        "would extend to {requested_end} for {extension_charge} and "
        "has waited {days_pending} day(s). The decision must come "
        "from someone other than whoever recorded it."
        "\n\n{company_name}",
    ),
    _email(
        "extension_request_expired",
        "Extension request expired: {extension_reference} {hire_reference}",
        "Extension request {extension_reference} for hire "
        "{hire_reference} ({customer_name}), asked by {requested_by}, "
        "expired after {days_pending} day(s) before a decision; "
        "it cannot be approved late. "
        "Record a fresh request if the customer still wants to "
        "extend to {requested_end} for {extension_charge}."
        "\n\n{company_name}",
    ),
    _email(
        "telematics_stale",
        "Telematics stale: {registration}",
        "Vehicle {registration} has no telematics ping inside the "
        "stale window (last ping {last_ping_at}). Check the tracker "
        "or import the latest export; journey and idle reports are "
        "only as current as the pings behind them."
        "\n\n{company_name}",
    ),
    _email(
        "experiment_due_conclusion",
        "Experiment due a conclusion: {experiment_reference} {experiment_name}",
        "Pricing experiment {experiment_reference} ({experiment_name}) ended "
        "{ends_on}, {days_overdue} day(s) ago, with {assigned_customers} "
        "assigned customer(s). Record the segregated conclusion; nothing "
        "is repriced until an adopted experiment is explicitly applied."
        "\n\n{company_name}",
    ),
    _email(
        "dismantle_plan_overdue",
        "Dismantle plan overdue: {plan_reference} {hire_reference}",
        "Dismantle plan {plan_reference} ({plan_name}) for hire "
        "{hire_reference} ({customer_name}) planned to end {planned_end}, "
        "{days_overdue} day(s) ago, with {overdue_steps} overdue step(s). "
        "Finish the strike and record recovery, or replan deliberately."
        "\n\n{company_name}",
    ),
    _email(
        "renewal_case_due",
        "Renewal due: {renewal_reference} {policy_reference}",
        "Renewal case {renewal_reference} for {policy_kind} policy "
        "{policy_reference} with {policy_insurer} is due {due_on} "
        "({days_to_due} day(s) to due, {quote_count} quote(s) recorded). "
        "Accept a quote segregated from whoever opened the case, or "
        "record the decline; cover must not lapse by oversight."
        "\n\n{company_name}",
    ),
    _email(
        "handover_expiring",
        "Handover expiring: {handover_reference} {hire_reference}",
        "Handover certificate {handover_reference} for hire "
        "{hire_reference} ({customer_name}), tag {tag_kind}, expires "
        "{expires_on} ({days_to_expiry} day(s) left). Re-inspect and "
        "re-issue, or revoke deliberately; an expired certificate "
        "must not be relied on."
        "\n\n{company_name}",
    ),
    _email(
        "supplier_review_open",
        "Supplier review open: {review_reference} {supplier_name}",
        "Supplier review {review_reference} for {supplier_name} "
        "(score {score_bp}bp at opening) was opened {opened_on} by "
        "{opened_by} and has waited {days_open} day(s). Decide it "
        "segregated from the opener, or cancel it with a reason."
        "\n\n{company_name}",
    ),
    _email(
        "customer_health_watch",
        "Customer health watch: {customer_name}",
        "{customer_name} scores {score_bp}bp ({band}) on the customer "
        "health score. Review payment, disputes, utilisation and "
        "tenure before extending further credit."
        "\n\n{company_name}",
    ),
    _email(
        "welfare_high_band",
        "Welfare high band: {check_reference} {member_name}",
        "Welfare check {check_reference} for {member_name} ({crew_name}) "
        "is in the high fatigue band: {weekly_minutes} worked minutes a "
        "week over the window, longest streak {longest_streak_days} "
        "day(s), checked by {checked_by} on {checked_on} "
        "({days_open} day(s) ago). Raise and complete actions, then "
        "complete the check segregated from the checker."
        "\n\n{company_name}",
    ),
    _email(
        "design_check_stale",
        "Design check stale: {check_reference} {design_reference}",
        "Independent design check {check_reference} for design "
        "{design_reference} ({design_name}), designer {designer}, "
        "checker {checker}, was requested {requested_on} and has "
        "waited {days_open} day(s) with {open_critical} open critical "
        "and {open_major} open major finding(s). The checker should "
        "decide it, or it should be cancelled with a reason."
        "\n\n{company_name}",
    ),
    _email(
        "near_miss_serious_open",
        "Serious near miss open: {near_miss_reference}",
        "Near miss {near_miss_reference} ({category}, {severity}) "
        "occurred {occurred_on}, was reported by {reported_by}, and "
        "has waited {days_open} day(s) for segregated review. Review "
        "it segregated from the reporter, or close it with notes "
        "saying what changed."
        "\n\n{company_name}",
    ),
)

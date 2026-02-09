"""API methods for operations: stock, sites, safety and delivery.

Bound from service signatures like every other method table;
merged into the registry in :mod:`standfast.api_methods`.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.approval_apply import apply_chain
from standfast.approval_delegations import (
    create_delegation,
    list_delegations,
    revoke_delegation,
)
from standfast.approval_reports import approval_ageing, approval_summary, pending_by_approver
from standfast.approvals import (
    cancel_chain,
    create_chain,
    decide_step,
    expire_chains,
    get_chain,
    list_chains,
)
from standfast.capacity import (
    apply_rebalance,
    create_plan,
    get_plan,
    list_plans,
    overflow_report,
    rebalance_suggestions,
)
from standfast.checklist_reports import trend_by_item
from standfast.checklists import get_checklist, list_checklists, list_templates
from standfast.competency import (
    list_assessments,
    list_requirements,
    record_assessment,
    remove_requirement,
    set_requirement,
)
from standfast.competency_reports import (
    apply_suggestions,
    booking_suggestions,
    expiry_forecast,
    gap_report,
)
from standfast.contract_profitability import (
    contract_cohorts,
    contract_profitability,
    contract_profitability_list,
    renewal_inputs,
)
from standfast.data_quality import (
    create_rule,
    install_standard_rules,
    list_rules,
    run_rules,
    set_rule_enabled,
)
from standfast.data_quality import get_run as get_data_quality_run
from standfast.data_quality import list_runs as list_data_quality_runs
from standfast.data_quality_reports import (
    data_quality_summary,
    data_quality_trend,
    persistent_violations,
)
from standfast.disposal import (
    create_lot,
    get_lot,
    list_lots,
    open_lot,
    record_bid,
)
from standfast.disposal_award import award_lot, disposal_ageing, disposal_report, settle_lot
from standfast.investigation_actions import (
    add_recommendation,
    convert_recommendation,
    list_recommendations,
    reject_recommendation,
)
from standfast.investigation_reports import (
    investigation_ageing,
    investigation_summary,
    root_cause_report,
)
from standfast.investigations import (
    add_evidence,
    cancel_investigation,
    conclude_investigation,
    get_investigation,
    list_investigations,
    open_investigation,
    sign_off_investigation,
)
from standfast.lifecycle import (
    component_lifecycle,
    list_lifecycle_events,
    record_lifecycle_event,
    set_expected_life,
)
from standfast.lifecycle_reports import (
    age_profile,
    lifecycle_summary,
    remaining_life,
    replacement_forecast,
)
from standfast.load_checks import (
    get_load_check,
    list_load_checks,
    load_check_summary,
    record_load_check,
)
from standfast.onboarding import (
    activate_case,
    approve_case,
    get_case,
    list_cases,
    onboarding_summary,
    open_case,
    record_check,
    reject_case,
    withdraw_case,
)
from standfast.optimisation import apply_run, get_run, run_optimisation
from standfast.optimisation import list_runs as list_optimisation_runs
from standfast.optimisation_reports import run_summary
from standfast.portal_packs import due_packs, generate_pack, get_pack, list_packs
from standfast.programme_phases import (
    add_phase,
    cancel_phase,
    complete_phase,
    link_phase_hire,
    link_phase_job,
    reschedule_phase,
    start_phase,
)
from standfast.programme_schedule import (
    add_dependency,
    critical_path,
    programme_timeline,
    remove_dependency,
    slippage_report,
)
from standfast.programmes import (
    activate_programme,
    cancel_programme,
    complete_programme,
    create_programme,
    get_programme,
    list_programmes,
)
from standfast.quality_audit_findings import (
    add_action,
    add_finding,
    cancel_action,
    close_finding,
    complete_action,
    list_findings,
    overdue_actions,
    verify_action,
)
from standfast.quality_audit_reports import audit_summary, audit_trend
from standfast.quality_audits import (
    cancel_audit,
    close_audit,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
)
from standfast.roster import (
    apply_rotation,
    archive_period,
    assign_day,
    create_pattern,
    create_period,
    get_period,
    list_patterns,
    list_periods,
    publish_period,
    remove_assignment,
    retire_pattern,
)
from standfast.roster_reports import roster_conflicts, roster_fairness, validate_period
from standfast.scaffold_tags import (
    create_tag,
    get_tag,
    list_tags,
    reassess_tag,
    tag_report,
)
from standfast.weather import get_weather, list_weather, record_weather, weather_for_date
from standfast.weather_reports import job_weather_risk, postponement_suggestion, weather_coverage
from standfast.yard_audit_reports import audit_summary as yard_audit_summary
from standfast.yard_audit_reports import audit_trend as yard_audit_trend
from standfast.yard_audit_reports import open_actions as yard_open_actions
from standfast.yard_audits import add_item as yard_add_item
from standfast.yard_audits import answer_item as yard_answer_item
from standfast.yard_audits import cancel_audit as yard_cancel_audit
from standfast.yard_audits import complete_action as yard_complete_action
from standfast.yard_audits import complete_audit as yard_complete_audit
from standfast.yard_audits import get_audit as yard_get_audit
from standfast.yard_audits import list_audits as yard_list_audits
from standfast.yard_audits import schedule_audit as yard_schedule_audit
from standfast.yard_audits import start_audit as yard_start_audit
from standfast.yard_audits import verify_action as yard_verify_action

m = bind_service

OPERATIONS_METHODS: MethodTable = {
    "optimisation.list": m(list_optimisation_runs, "stock optimisation runs"),
    "optimisation.get": m(
        get_run, "one optimisation run with component lines", rename={"run_id": "id"}
    ),
    "optimisation.summary": m(
        run_summary, "optimisation headline numbers", rename={"run_id": "id"}
    ),
    "optimisation.run": m(
        run_optimisation,
        "compute a safety-stock optimisation run",
        exclude=("review_days", "history_weeks", "default_lead_days", "notes"),
    ),
    "optimisation.apply": m(
        apply_run, "create draft purchase orders from a run", rename={"run_id": "id"}
    ),
    "checklist.templates": m(list_templates, "inspection checklist templates"),
    "checklist.list": m(list_checklists, "checklist inspections"),
    "checklist.get": m(
        get_checklist, "one checklist with per-item results", rename={"checklist_id": "id"}
    ),
    "checklist.trend": m(trend_by_item, "failure rate per checklist item"),
    "portal.list": m(list_packs, "customer portal packs"),
    "portal.get": m(get_pack, "one portal pack with generation log", rename={"pack_id": "id"}),
    "portal.due": m(due_packs, "portal packs due"),
    "portal.generate": m(
        generate_pack, "generate a portal pack (record only, never sent)", rename={"pack_id": "id"}
    ),
    "tag.list": m(list_tags, "scaffold tags, red first"),
    "tag.get": m(get_tag, "one scaffold tag with history", rename={"tag_id": "id"}),
    "tag.report": m(tag_report, "active tags by colour"),
    "tag.create": m(create_tag, "hang a tag (colour derived)"),
    "tag.reassess": m(reassess_tag, "re-derive one tag's colour", rename={"tag_id": "id"}),
    "capacity.list": m(list_plans, "capacity plans"),
    "capacity.get": m(get_plan, "one capacity plan with lines", rename={"plan_id": "id"}),
    "capacity.overflow": m(overflow_report, "projected overflow by yard", rename={"plan_id": "id"}),
    "capacity.suggestions": m(rebalance_suggestions, "rebalancing moves", rename={"plan_id": "id"}),
    "capacity.create": m(create_plan, "snapshot locations and project stock", exclude=("notes",)),
    "capacity.apply": m(
        apply_rebalance, "create draft transfers from suggestions", rename={"plan_id": "id"}
    ),
    "weather.list": m(list_weather, "weather records"),
    "weather.get": m(get_weather, "one weather record", rename={"weather_id": "id"}),
    "weather.for_date": m(weather_for_date, "applicable record for a date (unknown is not safe)"),
    "weather.record": m(record_weather, "record an observation or forecast (supersedes active)"),
    "weather.risk": m(job_weather_risk, "scheduled jobs with derived weather risk"),
    "weather.postpone": m(postponement_suggestion, "suggest a later clear date for an at-risk job"),
    "weather.coverage": m(weather_coverage, "forecast coverage and gaps"),
    "disposal.list": m(list_lots, "disposal lots"),
    "disposal.get": m(get_lot, "one lot with items and bids", rename={"lot_id": "id"}),
    "disposal.report": m(disposal_report, "proceeds and gain/loss by status"),
    "disposal.ageing": m(disposal_ageing, "open lots past close, awarded awaiting settlement"),
    "disposal.create": m(create_lot, "create a draft disposal lot"),
    "disposal.open": m(open_lot, "open a lot for bids", rename={"lot_id": "id"}),
    "disposal.bid": m(record_bid, "record a bid (must beat the highest)", rename={"lot_id": "id"}),
    "disposal.award": m(
        award_lot, "award to the highest bid (segregated)", rename={"lot_id": "id"}
    ),
    "disposal.settle": m(settle_lot, "record settlement money received", rename={"lot_id": "id"}),
    "quality_audit.list": m(list_audits, "quality audits"),
    "quality_audit.get": m(
        get_audit, "one audit with findings and actions", rename={"audit_id": "id"}
    ),
    "quality_audit.schedule": m(schedule_audit, "schedule an audit against one scope"),
    "quality_audit.start": m(start_audit, "start a scheduled audit", rename={"audit_id": "id"}),
    "quality_audit.finding_add": m(
        add_finding, "raise a finding on an in-progress audit", rename={"audit_id": "id"}
    ),
    "quality_audit.findings": m(list_findings, "audit findings"),
    "quality_audit.action_add": m(add_action, "assign a corrective action"),
    "quality_audit.action_complete": m(complete_action, "complete a corrective action"),
    "quality_audit.action_verify": m(verify_action, "verify a completed action (segregated)"),
    "quality_audit.action_cancel": m(cancel_action, "cancel a corrective action"),
    "quality_audit.finding_close": m(close_finding, "close or accept a finding"),
    "quality_audit.complete": m(
        complete_audit, "complete audit fieldwork", rename={"audit_id": "id"}
    ),
    "quality_audit.close": m(
        close_audit, "close a completed audit (segregated)", rename={"audit_id": "id"}
    ),
    "quality_audit.cancel": m(cancel_audit, "cancel a live audit", rename={"audit_id": "id"}),
    "quality_audit.overdue_actions": m(overdue_actions, "corrective actions past due"),
    "quality_audit.summary": m(audit_summary, "audit position and rates"),
    "quality_audit.trend": m(audit_trend, "findings by month and category"),
    "onboarding.list": m(list_cases, "onboarding cases"),
    "onboarding.get": m(get_case, "one case with checks", rename={"case_id": "id"}),
    "onboarding.open": m(open_case, "open an onboarding case"),
    "onboarding.check": m(
        record_check, "record a credit, insurance or survey check", rename={"case_id": "id"}
    ),
    "onboarding.approve": m(approve_case, "approve a case (segregated)", rename={"case_id": "id"}),
    "onboarding.reject": m(reject_case, "reject a case (segregated)", rename={"case_id": "id"}),
    "onboarding.withdraw": m(withdraw_case, "opener withdraws a case", rename={"case_id": "id"}),
    "onboarding.activate": m(
        activate_case, "create customer and site atomically", rename={"case_id": "id"}
    ),
    "onboarding.summary": m(onboarding_summary, "onboarding funnel"),
    "programme.create": m(create_programme, "create a draft programme"),
    "programme.list": m(list_programmes, "list programmes"),
    "programme.get": m(get_programme, "one programme with phases", rename={"programme_id": "id"}),
    "programme.activate": m(
        activate_programme, "activate a programme", rename={"programme_id": "id"}
    ),
    "programme.complete": m(
        complete_programme, "complete a programme", rename={"programme_id": "id"}
    ),
    "programme.cancel": m(cancel_programme, "cancel a programme", rename={"programme_id": "id"}),
    "programme.phase_add": m(add_phase, "add a planned phase"),
    "programme.phase_reschedule": m(
        reschedule_phase, "move a planned phase", rename={"phase_id": "id"}
    ),
    "programme.phase_start": m(start_phase, "start a phase", rename={"phase_id": "id"}),
    "programme.phase_complete": m(complete_phase, "complete a phase", rename={"phase_id": "id"}),
    "programme.phase_cancel": m(cancel_phase, "cancel a phase", rename={"phase_id": "id"}),
    "programme.phase_link_hire": m(
        link_phase_hire, "link executing hire", rename={"phase_id": "id"}
    ),
    "programme.phase_link_job": m(link_phase_job, "link executing job", rename={"phase_id": "id"}),
    "programme.depend": m(
        add_dependency, "add a phase dependency (cycles refused)", rename={"phase_id": "id"}
    ),
    "programme.undepend": m(
        remove_dependency, "remove a phase dependency", rename={"phase_id": "id"}
    ),
    "programme.critical_path": m(
        critical_path, "critical path and float", rename={"programme_id": "id"}
    ),
    "programme.slippage": m(slippage_report, "forecast finish vs target"),
    "programme.timeline": m(programme_timeline, "live phases by site"),
    "load_check.record": m(record_load_check, "run and record a load check"),
    "load_check.list": m(list_load_checks, "list load checks"),
    "load_check.get": m(get_load_check, "one load check", rename={"load_check_id": "id"}),
    "load_check.summary": m(load_check_summary, "pass/fail position"),
    "investigation.open": m(open_investigation, "open an investigation on an incident"),
    "investigation.list": m(list_investigations, "list investigations"),
    "investigation.get": m(
        get_investigation,
        "one investigation with evidence and recommendations",
        rename={"investigation_id": "id"},
    ),
    "investigation.evidence": m(add_evidence, "append evidence", rename={"investigation_id": "id"}),
    "investigation.conclude": m(
        conclude_investigation,
        "record findings and root cause",
        rename={"investigation_id": "id"},
    ),
    "investigation.recommend": m(
        add_recommendation, "add a recommendation", rename={"investigation_id": "id"}
    ),
    "investigation.recommendations": m(list_recommendations, "list recommendations"),
    "investigation.action": m(
        convert_recommendation,
        "convert a recommendation to a corrective action",
        rename={"recommendation_id": "id"},
    ),
    "investigation.reject": m(
        reject_recommendation,
        "reject a recommendation with a reason",
        rename={"recommendation_id": "id"},
    ),
    "investigation.sign_off": m(
        sign_off_investigation,
        "segregated sign-off",
        rename={"investigation_id": "id"},
    ),
    "investigation.cancel": m(
        cancel_investigation, "cancel a live investigation", rename={"investigation_id": "id"}
    ),
    "investigation.summary": m(investigation_summary, "investigation position"),
    "investigation.root_causes": m(root_cause_report, "root-cause shares"),
    "investigation.ageing": m(investigation_ageing, "live and undecided ageing"),
    "approval.create": m(create_chain, "open an approval chain"),
    "approval.list": m(list_chains, "approval chains"),
    "approval.get": m(get_chain, "one chain with steps", rename={"chain_id": "id"}),
    "approval.decide": m(decide_step, "decide the current step", rename={"chain_id": "id"}),
    "approval.apply": m(apply_chain, "apply an approved chain once", rename={"chain_id": "id"}),
    "approval.cancel": m(
        cancel_chain, "requester cancels a pending chain", rename={"chain_id": "id"}
    ),
    "approval.expire": m(expire_chains, "expire lapsed pending chains"),
    "approval.delegate": m(create_delegation, "delegate approval authority"),
    "approval.delegations": m(list_delegations, "approval delegations"),
    "approval.revoke_delegation": m(
        revoke_delegation, "revoke a delegation", rename={"delegation_id": "id"}
    ),
    "approval.summary": m(approval_summary, "approval position"),
    "approval.queue": m(pending_by_approver, "pending steps by approver"),
    "approval.ageing": m(approval_ageing, "pending chains by expiry bucket"),
    "data_quality.rule_create": m(create_rule, "create a data-quality rule"),
    "data_quality.install_standard": m(
        install_standard_rules, "install the standard rule catalogue"
    ),
    "data_quality.rules": m(list_rules, "data-quality rules"),
    "data_quality.rule_enable": m(
        set_rule_enabled, "enable or disable a rule", rename={"rule_id": "id"}
    ),
    "data_quality.run": m(run_rules, "run enabled rules and store violations"),
    "data_quality.runs": m(list_data_quality_runs, "stored data-quality runs"),
    "data_quality.get_run": m(
        get_data_quality_run, "one run with violations", rename={"run_id": "id"}
    ),
    "data_quality.summary": m(data_quality_summary, "data-quality position"),
    "data_quality.trend": m(data_quality_trend, "violation trend over runs"),
    "data_quality.persistent": m(persistent_violations, "entities flagged in every recent run"),
    "roster.pattern_create": m(create_pattern, "create a shift pattern"),
    "roster.patterns": m(list_patterns, "shift patterns"),
    "roster.pattern_retire": m(
        retire_pattern, "retire a shift pattern", rename={"pattern_id": "id"}
    ),
    "roster.period_create": m(create_period, "create a roster period"),
    "roster.periods": m(list_periods, "roster periods"),
    "roster.get": m(get_period, "one period with assignments", rename={"period_id": "id"}),
    "roster.assign": m(assign_day, "assign a member-day"),
    "roster.unassign": m(remove_assignment, "remove an assignment", rename={"assignment_id": "id"}),
    "roster.rotation": m(apply_rotation, "apply a work/rest rotation"),
    "roster.validate": m(validate_period, "rest-rule validation", rename={"period_id": "id"}),
    "roster.conflicts": m(
        roster_conflicts, "roster versus jobs and leave", rename={"period_id": "id"}
    ),
    "roster.fairness": m(
        roster_fairness, "hours distribution fairness", rename={"period_id": "id"}
    ),
    "roster.publish": m(publish_period, "segregated publish", rename={"period_id": "id"}),
    "roster.archive": m(archive_period, "archive a published period", rename={"period_id": "id"}),
    "lifecycle.record": m(record_lifecycle_event, "record a lifecycle event"),
    "lifecycle.events": m(list_lifecycle_events, "lifecycle events"),
    "lifecycle.get": m(component_lifecycle, "one line's lifecycle record"),
    "lifecycle.set_life": m(set_expected_life, "set expected life years"),
    "lifecycle.age_profile": m(age_profile, "age profile against expected life"),
    "lifecycle.remaining": m(remaining_life, "remaining life, calendar and wear-adjusted"),
    "lifecycle.forecast": m(replacement_forecast, "replacement capital forecast"),
    "lifecycle.summary": m(lifecycle_summary, "lifecycle headline counts"),
    "contract.profitability": m(
        contract_profitability, "contract margin with accrued rebate", rename={"contract_id": "id"}
    ),
    "contract.profitability_list": m(contract_profitability_list, "contract margins, worst first"),
    "contract.renewal": m(
        renewal_inputs, "renewal recommendation inputs", rename={"contract_id": "id"}
    ),
    "contract.cohorts": m(contract_cohorts, "contract margins by cohort"),
    "competency.requirement_set": m(set_requirement, "set a role competency requirement"),
    "competency.requirements": m(list_requirements, "competency requirements"),
    "competency.requirement_remove": m(
        remove_requirement, "remove a requirement", rename={"requirement_id": "id"}
    ),
    "competency.assess": m(record_assessment, "record a competency assessment"),
    "competency.assessments": m(list_assessments, "competency assessments"),
    "competency.gaps": m(gap_report, "competency gap report"),
    "competency.expiry": m(expiry_forecast, "competency expiry forecast"),
    "competency.suggestions": m(booking_suggestions, "booking suggestions for gaps"),
    "competency.apply_suggestions": m(apply_suggestions, "draft sessions for suggested cohorts"),
    "yard_audit.schedule": m(yard_schedule_audit, "schedule a yard safety audit"),
    "yard_audit.list": m(yard_list_audits, "yard audits"),
    "yard_audit.get": m(yard_get_audit, "one yard audit", rename={"audit_id": "id"}),
    "yard_audit.start": m(yard_start_audit, "start a yard audit", rename={"audit_id": "id"}),
    "yard_audit.item_add": m(yard_add_item, "add a checklist item", rename={"audit_id": "id"}),
    "yard_audit.item_answer": m(
        yard_answer_item, "answer a checklist item", rename={"item_id": "id"}
    ),
    "yard_audit.action_complete": m(
        yard_complete_action, "complete an audit action", rename={"item_id": "id"}
    ),
    "yard_audit.action_verify": m(
        yard_verify_action, "verify an audit action segregated", rename={"item_id": "id"}
    ),
    "yard_audit.complete": m(
        yard_complete_audit, "complete a yard audit", rename={"audit_id": "id"}
    ),
    "yard_audit.cancel": m(yard_cancel_audit, "cancel a yard audit", rename={"audit_id": "id"}),
    "yard_audit.actions": m(yard_open_actions, "open yard-audit actions"),
    "yard_audit.trend": m(yard_audit_trend, "yard-audit score trend"),
    "yard_audit.summary": m(yard_audit_summary, "yard-audit summary"),
}

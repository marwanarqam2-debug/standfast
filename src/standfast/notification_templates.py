"""Notification templates: defaults, rendering, administration.

Split from :mod:`standfast.notifications` (the outbox) at the
template seam: this module owns what a message says, the outbox
owns that a message is due. Rendering refuses missing or unused
variables, and escapes values for HTML on request.
"""

from __future__ import annotations

import html
from string import Formatter
from typing import Any

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import require_actor, require_choice, require_text

CHANNELS = ("email", "sms", "letter")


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
)


def template_variables(subject: str, body: str) -> set[str]:
    names: set[str] = set()
    for text in (subject, body):
        for _literal, field, _spec, _conv in Formatter().parse(text):
            if field is not None:
                if not field.isidentifier():
                    raise ValidationError(
                        f"template variable {field!r} is not a plain name",
                        code="template_variable_invalid",
                    )
                names.add(field)
    return names


def render_template(
    subject: str, body: str, variables: dict[str, Any], *, escape_html: bool = False
) -> tuple[str, str]:
    """Fill ``{name}`` placeholders; refuse missing or unused variables."""
    needed = template_variables(subject, body)
    missing = sorted(needed - variables.keys())
    if missing:
        raise ValidationError(
            f"missing template variable(s): {', '.join(missing)}",
            code="template_variable_missing",
        )
    unused = sorted(variables.keys() - needed)
    if unused:
        raise ValidationError(
            f"unused template variable(s): {', '.join(unused)}",
            code="template_variable_unused",
        )
    values = {
        name: html.escape(str(value), quote=True) if escape_html else str(value)
        for name, value in variables.items()
    }
    return subject.format_map(values), body.format_map(values)


def create_template(
    db: Database,
    *,
    actor: str,
    code: str,
    channel: str = "email",
    subject: str = "",
    body: str,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_text(code, field="template code", max_length=80)
    require_choice(channel, CHANNELS, field="channel")
    clean_body = require_text(body, field="template body", max_length=10000)
    template_variables(subject, clean_body)  # validate placeholders now
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM notification_templates WHERE code = ?", (clean_code,)):
            raise ConflictError(f"template {clean_code!r} already exists", code="template_exists")
        cursor = conn.execute(
            "INSERT INTO notification_templates (code, channel, subject, body,"
            " created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (clean_code, channel, subject, clean_body, actor, db.now_iso(), db.now_iso()),
        )
        template_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "notification_template.create",
            "notification_template",
            template_id,
            {"code": clean_code, "channel": channel},
        )
        row = fetch_required(
            conn, "SELECT * FROM notification_templates WHERE id = ?", (template_id,)
        )
        return row


def install_default_templates(db: Database, *, actor: str) -> Row:
    """Install the standard templates that are missing; idempotent."""
    actor = require_actor(actor)
    installed: list[str] = []
    with db.transaction() as conn:
        for code, channel, subject, body in DEFAULT_TEMPLATES:
            cursor = conn.execute(
                "INSERT INTO notification_templates (code, channel, subject, body,"
                " created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (code) DO NOTHING",
                (code, channel, subject, body, actor, db.now_iso(), db.now_iso()),
            )
            if cursor.rowcount:
                installed.append(code)
        if installed:
            db.audit(
                conn,
                actor,
                "notification_template.install_defaults",
                "notification_template",
                None,
                {"installed": installed},
            )
    return {"installed": installed, "templates": list_templates(db)}


def list_templates(db: Database, *, status: str | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM notification_templates WHERE (? IS NULL OR status = ?) ORDER BY code",
            (status, status),
        )


def retire_template(db: Database, *, actor: str, code: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        cursor = conn.execute(
            "UPDATE notification_templates SET status = 'retired', updated_at = ?"
            " WHERE code = ? AND status = 'active'",
            (db.now_iso(), code),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"active template {code!r} does not exist", code="template_not_found"
            )
        db.audit(
            conn,
            actor,
            "notification_template.retire",
            "notification_template",
            None,
            {"code": code},
        )
        row = fetch_required(conn, "SELECT * FROM notification_templates WHERE code = ?", (code,))
        return row


def update_template(
    db: Database,
    *,
    actor: str,
    code: str,
    subject: str | None = None,
    body: str | None = None,
    channel: str | None = None,
) -> Row:
    """Edit an active template; queued notifications keep their variables.

    A queued notification renders against the template as it stands
    at render time, so editing a template to need new variables can
    strand queued rows -- rendering then refuses loudly with the
    missing variable named, rather than sending a half-filled text.
    """
    actor = require_actor(actor)
    if subject is None and body is None and channel is None:
        raise ValidationError("nothing to update", code="template_update_empty")
    if channel is not None:
        require_choice(channel, CHANNELS, field="channel")
    with db.transaction() as conn:
        template = fetch_one(
            conn,
            "SELECT * FROM notification_templates WHERE code = ? AND status = 'active'",
            (code,),
        )
        if template is None:
            raise NotFoundError(
                f"active template {code!r} does not exist", code="template_not_found"
            )
        new_subject = subject if subject is not None else str(template["subject"])
        new_body = (
            require_text(body, field="template body", max_length=10000)
            if body is not None
            else str(template["body"])
        )
        template_variables(new_subject, new_body)
        conn.execute(
            "UPDATE notification_templates SET subject = ?, body = ?,"
            " channel = COALESCE(?, channel), updated_at = ? WHERE id = ?",
            (new_subject, new_body, channel, db.now_iso(), template["id"]),
        )
        db.audit(
            conn,
            actor,
            "notification_template.update",
            "notification_template",
            int(template["id"]),
            {"code": code},
        )
        row = fetch_required(
            conn, "SELECT * FROM notification_templates WHERE id = ?", (template["id"],)
        )
        return row

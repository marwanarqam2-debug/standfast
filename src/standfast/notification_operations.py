"""Operational reminder generators: stock, sites, safety, delivery.

Record-only; nothing is sent anywhere. Generators dedupe per
record per week unless stated otherwise.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.competency_reports import expiry_forecast
from standfast.lifecycle_reports import age_profile
from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_internal_reminders, week_key
from standfast.onboarding import onboarding_summary
from standfast.portal_access_reports import expiring_grants
from standfast.portal_packs import due_packs
from standfast.quality_audit_findings import overdue_actions
from standfast.store import Database, Row, fetch_all
from standfast.subcontractor_capacity import capacity_calendar
from standfast.telematics_reports import telematics_summary
from standfast.weather_reports import job_weather_risk
from standfast.yard_audit_reports import open_actions

STALE_CHECKLIST_DAYS = 7


def run_portal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    items = reminder_items(
        due_packs(db, as_of=as_of),
        template_code="portal_pack_due",
        variables=(
            ("pack_reference", "reference"),
            ("pack_name", "name"),
            "customer_name",
            "next_due_on",
        ),
        dedupe_key=lambda row: f"portal:due:{row['id']}:{row['next_due_on']}",
        entity_type="portal_pack",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_checklist_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    cutoff = (as_of - timedelta(days=STALE_CHECKLIST_DAYS)).isoformat()
    with db.read() as conn:
        stale = fetch_all(
            conn,
            "SELECT ci.id, ci.reference, ci.started_on, ci.inspector,"
            " h.reference AS hire_reference FROM checklist_inspections ci"
            " JOIN hires h ON h.id = ci.hire_id"
            " WHERE ci.status = 'in_progress' AND ci.started_on <= ?"
            " ORDER BY ci.started_on, ci.id",
            (cutoff,),
        )
    week = as_of.isocalendar()
    week_key = f"{week.year}-W{week.week:02d}"
    items = reminder_items(
        stale,
        template_code="checklist_stale",
        variables=(
            ("checklist_reference", "reference"),
            "hire_reference",
            "inspector",
            "started_on",
        ),
        dedupe_key=lambda row: f"checklist:stale:{row['id']}:{week_key}",
        entity_type="checklist_inspection",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_tag_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        red = fetch_all(
            conn,
            "SELECT t.id, t.reference, t.label, t.current_reason,"
            " h.reference AS hire_reference FROM scaffold_tags t"
            " JOIN hires h ON h.id = t.hire_id"
            " WHERE t.status = 'active' AND t.current_kind = 'red' ORDER BY t.id",
        )
    items = reminder_items(
        red,
        template_code="tag_red",
        variables=(
            ("tag_reference", "reference"),
            ("tag_label", "label"),
            "hire_reference",
            ("reason", "current_reason"),
        ),
        dedupe_key=lambda row: f"tag:red:{row['id']}:{week_key(as_of)}",
        entity_type="scaffold_tag",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_capacity_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        plans = fetch_all(
            conn,
            "SELECT p.id, p.reference, p.name,"
            " SUM(l.overflow_units) AS overflow_units"
            " FROM capacity_plans p"
            " JOIN capacity_plan_lines l ON l.plan_id = p.id"
            " WHERE p.status = 'draft' GROUP BY p.id"
            " HAVING SUM(l.overflow_units) > 0 ORDER BY p.id",
        )
    items = reminder_items(
        plans,
        template_code="capacity_overflow",
        variables=(("plan_reference", "reference"), ("plan_name", "name"), "overflow_units"),
        dedupe_key=lambda row: f"capacity:overflow:{row['id']}:{week_key(as_of)}",
        entity_type="capacity_plan",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_weather_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    report = job_weather_risk(db, date_from=as_of, date_to=as_of + timedelta(days=2))
    items = reminder_items(
        [row for row in report["jobs"] if row["risk"] == "at_risk"],
        template_code="weather_risk",
        variables=(
            "job_reference",
            ("job_kind", "kind"),
            "scheduled_date",
            ("breaches", lambda row: "; ".join(row["breaches"])),
            "forecast_reference",
        ),
        dedupe_key=lambda row: f"weather:risk:{row['job_id']}:{row['scheduled_date']}",
        entity_type="job",
        entity_id="job_id",
        due_on="scheduled_date",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_capacity_overcommit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    calendar = capacity_calendar(db, date_from=as_of, date_to=as_of + timedelta(days=13))
    items = reminder_items(
        [entry for entry in calendar["calendar"] if entry["overcommitted"]],
        template_code="subcontractor_overcommit",
        variables=(
            "subcontractor_name",
            ("capacity_date", "date"),
            "crews_available",
            "work_orders",
        ),
        dedupe_key=lambda row: f"subcontractor:overcommit:{row['subcontractor_id']}:{row['date']}",
        entity_type="subcontractor",
        entity_id="subcontractor_id",
        due_on="date",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_disposal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        lots = fetch_all(
            conn,
            "SELECT l.*, (SELECT MAX(b.amount_cents) FROM disposal_bids b"
            "  WHERE b.lot_id = l.id AND b.status = 'active') AS highest_bid_cents"
            " FROM disposal_lots l WHERE l.status = 'open'"
            " AND l.closes_on BETWEEN ? AND ? ORDER BY l.closes_on, l.id",
            (as_of.isoformat(), (as_of + timedelta(days=2)).isoformat()),
        )
    items = reminder_items(
        lots,
        template_code="disposal_closing",
        variables=(
            ("lot_reference", "reference"),
            ("lot_title", "title"),
            "closes_on",
            (
                "highest_bid",
                lambda row: (
                    format_money(int(row["highest_bid_cents"]))
                    if row["highest_bid_cents"] is not None
                    else "none yet"
                ),
            ),
            ("reserve", lambda row: format_money(int(row["reserve_cents"]))),
        ),
        dedupe_key=lambda row: f"disposal:closing:{row['id']}:{row['closes_on']}",
        entity_type="disposal_lot",
        due_on="closes_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_corrective_action_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    items = reminder_items(
        overdue_actions(db, as_of=as_of),
        template_code="corrective_action_overdue",
        variables=(
            "finding_reference",
            "audit_reference",
            "severity",
            "owner",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"quality:action-overdue:{row['id']}:{row['due_on']}",
        entity_type="quality_audit",
        entity_id="audit_id",
        due_on="due_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_onboarding_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    summary = onboarding_summary(db, as_of=as_of)
    items = reminder_items(
        [row for row in summary["live_cases"] if int(row["age_days"]) >= 14],
        template_code="onboarding_stale",
        variables=(
            ("case_reference", "reference"),
            "company_name",
            "opened_on",
            "age_days",
        ),
        dedupe_key=lambda row: f"onboarding:stale:{row['reference']}:{row['opened_on']}",
        entity_type="onboarding_case",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_programme_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        late = fetch_all(
            conn,
            "SELECT ph.id, ph.name, ph.planned_end_on, ph.programme_id,"
            " p.reference AS programme_reference,"
            " CAST(julianday(?) - julianday(ph.planned_end_on) AS INTEGER)"
            "   AS days_late"
            " FROM programme_phases ph JOIN programmes p ON p.id = ph.programme_id"
            " WHERE p.status IN ('draft', 'active')"
            " AND ph.status IN ('planned', 'in_progress')"
            " AND ph.planned_end_on < ? ORDER BY ph.planned_end_on, ph.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
    items = reminder_items(
        late,
        template_code="programme_phase_late",
        variables=(
            "programme_reference",
            ("phase_name", "name"),
            "planned_end_on",
            "days_late",
        ),
        dedupe_key=lambda row: f"programme:phase-late:{row['id']}:{week_key(as_of)}",
        entity_type="programme",
        entity_id="programme_id",
        due_on="planned_end_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_load_check_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    since = (as_of - timedelta(days=6)).isoformat()
    with db.read() as conn:
        failed = fetch_all(
            conn,
            "SELECT id, reference, title, checked_on FROM load_checks"
            " WHERE overall_pass = 0 AND checked_on BETWEEN ? AND ?"
            " ORDER BY checked_on, id",
            (since, as_of.isoformat()),
        )
    items = reminder_items(
        failed,
        template_code="load_check_failed",
        variables=(
            ("check_reference", "reference"),
            "title",
            "checked_on",
        ),
        dedupe_key=lambda row: f"loadcheck:failed:{row['id']}",
        entity_type="load_check",
        due_on="checked_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_investigation_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        overdue = fetch_all(
            conn,
            "SELECT v.id, v.reference, v.title, v.lead_investigator, v.due_on,"
            " i.reference AS incident_reference,"
            " CAST(julianday(?) - julianday(v.due_on) AS INTEGER) AS days_overdue"
            " FROM incident_investigations v JOIN incidents i ON i.id = v.incident_id"
            " WHERE v.status IN ('open', 'concluded') AND v.due_on < ?"
            " ORDER BY v.due_on, v.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
        undecided = fetch_all(
            conn,
            "SELECT r.id, r.description, r.owner, r.due_on, r.priority,"
            " v.id AS investigation_id, v.reference AS investigation_reference,"
            " CAST(julianday(?) - julianday(r.due_on) AS INTEGER) AS days_overdue"
            " FROM investigation_recommendations r"
            " JOIN incident_investigations v ON v.id = r.investigation_id"
            " WHERE r.status = 'open' AND r.due_on < ?"
            " ORDER BY r.due_on, r.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
    items = reminder_items(
        overdue,
        template_code="investigation_overdue",
        variables=(
            ("investigation_reference", "reference"),
            "incident_reference",
            "title",
            "lead_investigator",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"investigation:overdue:{row['id']}:{week_key(as_of)}",
        entity_type="incident_investigation",
        due_on="due_on",
    ) + reminder_items(
        undecided,
        template_code="recommendation_undecided",
        variables=(
            "investigation_reference",
            "description",
            "owner",
            "priority",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"recommendation:undecided:{row['id']}:{week_key(as_of)}",
        entity_type="incident_investigation",
        entity_id="investigation_id",
        due_on="due_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_approval_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Pending chains expiring within two days (or already past)."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT id, reference, title, subject_kind, subject_reference,"
            " requested_by, expires_on,"
            " CAST(julianday(expires_on) - julianday(?) AS INTEGER)"
            "   AS days_to_expiry"
            " FROM approval_chains WHERE status = 'pending'"
            " AND expires_on <= date(?, '+2 days')"
            " ORDER BY expires_on, id",
            (as_of.isoformat(), as_of.isoformat()),
        )
    items = reminder_items(
        rows,
        template_code="approval_expiring",
        variables=(
            ("chain_reference", "reference"),
            "title",
            "subject_kind",
            "subject_reference",
            "requested_by",
            "expires_on",
            "days_to_expiry",
        ),
        dedupe_key=lambda row: f"approval:expiring:{row['id']}:{week_key(as_of)}",
        entity_type="approval_chain",
        due_on="expires_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_data_quality_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """The latest run, once, when it found error/critical violations."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM data_quality_runs"
            " WHERE critical_count + error_count > 0 AND run_on <= ?"
            " ORDER BY run_on DESC, id DESC LIMIT 1",
            (as_of.isoformat(),),
        )
    items = reminder_items(
        rows,
        template_code="data_quality_violations",
        variables=(
            ("run_reference", "reference"),
            "run_on",
            "rules_evaluated",
            "violation_count",
            "critical_count",
            "error_count",
            "warning_count",
            "info_count",
        ),
        dedupe_key=lambda row: f"data-quality:run:{row['id']}",
        entity_type="data_quality_run",
        due_on="run_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_lifecycle_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Lines past expected life or due within the configured window."""
    profile = age_profile(db, as_of=as_of)
    rows = [
        row
        for row in profile["components"]
        if row["life_status"] in ("past_expected_life", "due_within_window")
    ]
    items = reminder_items(
        rows,
        template_code="lifecycle_replacement_due",
        variables=(
            "sku",
            "name",
            "life_status",
            "in_service_since",
            "expected_life_years",
            "end_of_expected_life",
            "in_service_quantity",
        ),
        dedupe_key=lambda row: f"lifecycle:due:{row['component_id']}:{week_key(as_of)}",
        entity_type="component",
        entity_id="component_id",
        due_on="end_of_expected_life",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_competency_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Assessments expiring within 90 days whose expiry opens a gap."""
    forecast = expiry_forecast(db, as_of=as_of, within_days=90)
    rows = [row for row in forecast["expiring"] if row["creates_gap"]]
    items = reminder_items(
        rows,
        template_code="competency_expiry",
        variables=(
            "member_name",
            "role",
            "course_code",
            ("held_level_name", "level_name"),
            "expires_on",
            "days_to_expiry",
            "required_level_name",
        ),
        dedupe_key=lambda row: (
            f"competency:expiry:{row['member_id']}:{row['course_code']}"
            f":{row['expires_on']}:{week_key(as_of)}"
        ),
        entity_type="crew_member",
        entity_id="member_id",
        due_on="expires_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_yard_audit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Open yard-audit actions past their due date."""
    rows = [row for row in open_actions(db, as_of=as_of) if row["overdue"]]
    items = reminder_items(
        rows,
        template_code="yard_audit_action_overdue",
        variables=(
            "audit_reference",
            "yard_name",
            "area",
            "severity",
            "action_owner",
            "action_due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"yard-audit:action:{row['id']}:{week_key(as_of)}",
        entity_type="yard_audit_item",
        entity_id="id",
        due_on="action_due_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_portal_grant_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Active portal grants expiring within thirty days."""
    items = reminder_items(
        expiring_grants(db, as_of=as_of, within_days=30),
        template_code="portal_grant_expiring",
        variables=(
            ("grant_reference", "reference"),
            "contact_name",
            "contact_email",
            "customer_name",
            "sections",
            "valid_to",
            "days_remaining",
        ),
        dedupe_key=lambda row: f"portal-grant:expiry:{row['id']}:{row['valid_to']}",
        entity_type="portal_access_grant",
        entity_id="id",
        due_on="valid_to",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_telematics_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Active vehicles with no ping inside the stale window."""
    summary = telematics_summary(db, as_of=as_of, stale_days=7)
    rows = []
    for row in summary["vehicles"]:
        if row["stale"] and row["status"] == "active":
            rows.append({**row, "last_ping_at": row["last_ping_at"] or "never"})
    items = reminder_items(
        rows,
        template_code="telematics_stale",
        variables=("registration", "last_ping_at"),
        dedupe_key=lambda row: f"telematics:stale:{row['vehicle_id']}:{week_key(as_of)}",
        entity_type="vehicle",
        entity_id="vehicle_id",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)

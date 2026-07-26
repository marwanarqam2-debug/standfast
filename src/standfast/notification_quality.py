"""Quality reminder generators: data quality, lifecycle, competency,
yard audits. Split from notification_operations at the size cap;
record-only, deduped per record per week unless stated otherwise.
"""

from __future__ import annotations

from datetime import date

from standfast.competency_reports import expiry_forecast
from standfast.lifecycle_reports import age_profile
from standfast.notification_generators import queue_internal, week_key
from standfast.store import Database, Row, fetch_all
from standfast.yard_audit_reports import open_actions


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
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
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


def run_lifecycle_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Lines past expected life or due within the configured window."""
    profile = age_profile(db, as_of=as_of)
    rows = [
        row
        for row in profile["components"]
        if row["life_status"] in ("past_expected_life", "due_within_window")
    ]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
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


def run_competency_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Assessments expiring within 90 days whose expiry opens a gap."""
    forecast = expiry_forecast(db, as_of=as_of, within_days=90)
    rows = [row for row in forecast["expiring"] if row["creates_gap"]]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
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


def run_yard_audit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Open yard-audit actions past their due date."""
    rows = [row for row in open_actions(db, as_of=as_of) if row["overdue"]]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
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

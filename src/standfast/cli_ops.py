"""CLI commands for crews, vehicles, jobs and inspections.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation here
first. Returning :data:`NOT_HANDLED` means the command belongs to the
main CLI. All rules live in the domain services -- this module only
parses arguments (including the ``severity:description`` defect and
``Name:role`` member shorthands) and passes them through.
"""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    date_or_today,
    make_dispatch,
    optional_date,
)
from standfast.diary import get_job, list_jobs, overdue_jobs
from standfast.errors import ValidationError
from standfast.inspections import inspection_due, list_inspections, record_inspection
from standfast.jobs import cancel_job, complete_job, reschedule_job, schedule_job, start_job
from standfast.money import parse_money
from standfast.validate import parse_date
from standfast.workforce import (
    add_crew_member,
    create_crew,
    create_vehicle,
    list_crews,
    list_members,
    list_vehicles,
    set_member_rate,
)


def _parse_defects(values: list[str] | None) -> list[tuple[str, str]]:
    defects = []
    for value in values or []:
        severity, sep, description = value.partition(":")
        if not sep or not description.strip():
            raise ValidationError(
                f"defect must be 'severity:description': {value!r}",
                code="defect_format_invalid",
            )
        defects.append((description.strip(), severity.strip()))
    return defects


def _parse_members(values: list[str] | None) -> list[tuple[str, str]]:
    members = []
    for value in values or []:
        name, sep, role = value.rpartition(":")
        if not sep or not name.strip() or not role.strip():
            raise ValidationError(
                f"member must be 'Name:role': {value!r}", code="member_format_invalid"
            )
        members.append((name.strip(), role.strip()))
    return members


_ROLES = ["supervisor", "advanced", "scaffolder", "labourer", "driver"]
_JOB_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]
_DEFECT = (
    "--defect",
    {
        "action": "append",
        "metavar": "SEVERITY:DESCRIPTION",
        "help": "defect found, repeatable; severities: minor, major, critical",
    },
)
_JOB_ID = ("job_id", {"type": int})
_WHEN = (
    ("--date", {"required": True, "help": "ISO date YYYY-MM-DD"}),
    ("--start", {"required": True, "help": "24-hour time HH:MM"}),
    ("--end", {"required": True, "help": "24-hour time HH:MM"}),
)

_CREW_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a crew",
        (
            ("--name", {"required": True}),
            (
                "--member",
                {
                    "action": "append",
                    "metavar": "NAME:ROLE",
                    "help": "crew member, repeatable; roles: supervisor, advanced, "
                    "scaffolder, labourer, driver",
                },
            ),
            ("--notes", {}),
        ),
    ),
    ("list", "list crews with member counts", (("--status", {"choices": ["active", "inactive"]}),)),
    (
        "member-add",
        "add a member to a crew",
        (
            ("crew_id", {"type": int}),
            ("--name", {"required": True}),
            ("--role", {"default": "scaffolder", "choices": _ROLES}),
            ("--phone", {}),
            ("--hourly-rate", {"help": "decimal amount, e.g. 24.00"}),
            (
                "--overtime-multiplier-bp",
                {"type": int, "default": 15000, "help": "15000 = time-and-a-half"},
            ),
        ),
    ),
    (
        "member-rate",
        "set a member's pay rate",
        (
            ("member_id", {"type": int}),
            ("--hourly-rate", {"required": True, "help": "decimal amount"}),
            ("--overtime-multiplier-bp", {"type": int}),
        ),
    ),
    ("members", "list crew members with rates", (("--crew-id", {"type": int}),)),
)

_VEHICLE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a vehicle",
        (
            ("--registration", {"required": True}),
            (
                "--kind",
                {"default": "truck", "choices": ["truck", "flatbed", "van", "pickup", "other"]},
            ),
            ("--capacity-kg", {"type": int, "default": 0, "help": "legacy name for payload"}),
            (
                "--payload-kg",
                {"type": int, "help": "legal load limit checked when loading deliveries"},
            ),
            ("--volume-litres", {"type": int, "default": 0, "help": "load volume in litres"}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list vehicles",
        (("--status", {"choices": ["active", "maintenance", "retired"]}),),
    ),
)

_JOB_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "schedule",
        "book a job in the diary",
        (
            ("--kind", {"required": True, "choices": _JOB_KINDS}),
            *_WHEN,
            ("--hire-id", {"type": int}),
            ("--customer-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--crew-id", {"type": int}),
            ("--vehicle-id", {"type": int}),
            (
                "--permit-required",
                {
                    "action": "store_true",
                    "help": "job cannot start without an approved permit covering its date",
                },
            ),
            (
                "--rams-required",
                {
                    "action": "store_true",
                    "help": "job cannot start without an approved risk assessment",
                },
            ),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list jobs in the diary",
        (
            ("--from", {"dest": "date_from", "help": "ISO date YYYY-MM-DD"}),
            ("--to", {"dest": "date_to", "help": "ISO date YYYY-MM-DD"}),
            ("--crew-id", {"type": int}),
            ("--vehicle-id", {"type": int}),
            (
                "--status",
                {"choices": ["scheduled", "in_progress", "completed", "cancelled"]},
            ),
            ("--kind", {"choices": _JOB_KINDS}),
            ("--hire-id", {"type": int}),
        ),
    ),
    ("show", "show one job", (_JOB_ID,)),
    (
        "reschedule",
        "move a scheduled job",
        (_JOB_ID, *_WHEN, ("--crew-id", {"type": int}), ("--vehicle-id", {"type": int})),
    ),
    ("cancel", "cancel a scheduled or in-progress job", (_JOB_ID, ("--reason", {}))),
    ("start", "start a scheduled job", (_JOB_ID,)),
    (
        "complete",
        "complete an in-progress job",
        (
            _JOB_ID,
            (
                "--inspection-result",
                {
                    "choices": ["pass", "fail", "advisory"],
                    "help": "inspect jobs only: record the inspection on completion",
                },
            ),
            _DEFECT,
            ("--inspection-notes", {}),
            ("--next-due", {"help": "bring next inspection forward (ISO date)"}),
            ("--override-reason", {}),
            ("--inspected-on", {"help": "inspection date (default: today)"}),
        ),
    ),
)

_INSPECTION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record an inspection",
        (
            ("--hire-id", {"type": int, "required": True}),
            ("--date", {"required": True, "help": "inspection date, ISO YYYY-MM-DD"}),
            ("--result", {"required": True, "choices": ["pass", "fail", "advisory"]}),
            _DEFECT,
            ("--next-due", {"help": "bring next inspection forward (ISO date)"}),
            ("--override-reason", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "inspection history for a hire",
        (("--hire-id", {"type": int, "required": True}),),
    ),
    (
        "due",
        "inspections due or overdue",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            (
                "--within-days",
                {
                    "type": int,
                    "default": 0,
                    "help": "also show inspections due within this many days",
                },
            ),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "crew", "manage scaffolding crews", _CREW_COMMANDS)
    add_group(sub, "vehicle", "manage vehicles", _VEHICLE_COMMANDS)
    add_group(sub, "job", "schedule and run jobs", _JOB_COMMANDS)
    add_group(sub, "inspection", "statutory scaffold inspections", _INSPECTION_COMMANDS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("crew", "add"): lambda db, a, actor: create_crew(
        db, actor=actor(a), name=a.name, members=_parse_members(a.member), notes=a.notes
    ),
    ("crew", "list"): lambda db, a, actor: list_crews(db, status=a.status),
    ("crew", "member-add"): lambda db, a, actor: add_crew_member(
        db,
        actor=actor(a),
        crew_id=a.crew_id,
        name=a.name,
        role=a.role,
        phone=a.phone,
        hourly_rate_cents=parse_money(a.hourly_rate, field="hourly rate") if a.hourly_rate else 0,
        overtime_multiplier_bp=a.overtime_multiplier_bp,
    ),
    ("crew", "member-rate"): lambda db, a, actor: set_member_rate(
        db,
        actor=actor(a),
        member_id=a.member_id,
        hourly_rate_cents=parse_money(a.hourly_rate, field="hourly rate"),
        overtime_multiplier_bp=a.overtime_multiplier_bp,
    ),
    ("crew", "members"): lambda db, a, actor: list_members(db, crew_id=a.crew_id),
    ("vehicle", "add"): lambda db, a, actor: create_vehicle(
        db,
        actor=actor(a),
        registration=a.registration,
        kind=a.kind,
        capacity_kg=a.capacity_kg,
        payload_kg=a.payload_kg,
        volume_litres=a.volume_litres,
        notes=a.notes,
    ),
    ("vehicle", "list"): lambda db, a, actor: list_vehicles(db, status=a.status),
    ("job", "schedule"): lambda db, a, actor: schedule_job(
        db,
        actor=actor(a),
        kind=a.kind,
        scheduled_date=parse_date(a.date, field="job date"),
        start_time=a.start,
        end_time=a.end,
        hire_id=a.hire_id,
        customer_id=a.customer_id,
        site_id=a.site_id,
        crew_id=a.crew_id,
        vehicle_id=a.vehicle_id,
        permit_required=a.permit_required,
        rams_required=a.rams_required,
        notes=a.notes,
    ),
    ("job", "list"): lambda db, a, actor: list_jobs(
        db,
        date_from=optional_date(a.date_from, "from date"),
        date_to=optional_date(a.date_to, "to date"),
        crew_id=a.crew_id,
        vehicle_id=a.vehicle_id,
        status=a.status,
        kind=a.kind,
        hire_id=a.hire_id,
    ),
    ("job", "show"): lambda db, a, actor: get_job(db, a.job_id),
    ("job", "reschedule"): lambda db, a, actor: reschedule_job(
        db,
        actor=actor(a),
        job_id=a.job_id,
        scheduled_date=parse_date(a.date, field="job date"),
        start_time=a.start,
        end_time=a.end,
        crew_id=a.crew_id,
        vehicle_id=a.vehicle_id,
    ),
    ("job", "cancel"): lambda db, a, actor: cancel_job(
        db, actor=actor(a), job_id=a.job_id, reason=a.reason
    ),
    ("job", "start"): lambda db, a, actor: start_job(db, actor=actor(a), job_id=a.job_id),
    ("job", "complete"): lambda db, a, actor: complete_job(
        db,
        actor=actor(a),
        job_id=a.job_id,
        inspection_result=a.inspection_result,
        inspection_defects=_parse_defects(a.defect),
        inspection_notes=a.inspection_notes,
        inspection_next_due=optional_date(a.next_due, "next due date"),
        inspection_override_reason=a.override_reason,
        inspected_on=optional_date(a.inspected_on, "inspection date"),
    ),
    ("inspection", "record"): lambda db, a, actor: record_inspection(
        db,
        actor=actor(a),
        hire_id=a.hire_id,
        inspected_on=parse_date(a.date, field="inspection date"),
        result=a.result,
        defects=_parse_defects(a.defect),
        next_due_date=optional_date(a.next_due, "next due date"),
        override_reason=a.override_reason,
        notes=a.notes,
    ),
    ("inspection", "list"): lambda db, a, actor: list_inspections(db, hire_id=a.hire_id),
    ("inspection", "due"): lambda db, a, actor: inspection_due(
        db, as_of=date_or_today(a.as_of, "as-of date"), within_days=a.within_days
    ),
    ("report", "jobs-overdue"): lambda db, a, actor: overdue_jobs(
        db, as_of=date_or_today(a.as_of, "as-of date")
    ),
}


dispatch = make_dispatch(_HANDLERS)

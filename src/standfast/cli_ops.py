"""CLI commands for crews, vehicles, jobs and inspections.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation here
first. Returning :data:`NOT_HANDLED` means the command belongs to the
main CLI. All rules live in the domain services -- this module only
parses arguments (including the ``severity:description`` defect and
``Name:role`` member shorthands) and passes them through.
"""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    optional_date,
    text_arg,
)
from standfast.diary import get_job, list_jobs, overdue_jobs
from standfast.errors import ValidationError
from standfast.inspections import inspection_due, list_inspections, record_inspection
from standfast.jobs import cancel_job, complete_job, reschedule_job, schedule_job, start_job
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
_JOB_ID = id_arg("job_id")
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
            text_arg("--name", required=True),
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
            id_arg("crew_id"),
            text_arg("--name", required=True),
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
            id_arg("member_id"),
            ("--hourly-rate", {"required": True, "help": "decimal amount"}),
            int_arg("--overtime-multiplier-bp"),
        ),
    ),
    ("members", "list crew members with rates", (int_arg("--crew-id"),)),
)

_VEHICLE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a vehicle",
        (
            text_arg("--registration", required=True),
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
            int_arg("--hire-id"),
            int_arg("--customer-id"),
            int_arg("--site-id"),
            int_arg("--crew-id"),
            int_arg("--vehicle-id"),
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
            int_arg("--crew-id"),
            int_arg("--vehicle-id"),
            (
                "--status",
                {"choices": ["scheduled", "in_progress", "completed", "cancelled"]},
            ),
            ("--kind", {"choices": _JOB_KINDS}),
            int_arg("--hire-id"),
        ),
    ),
    ("show", "show one job", (_JOB_ID,)),
    (
        "reschedule",
        "move a scheduled job",
        (_JOB_ID, *_WHEN, int_arg("--crew-id"), int_arg("--vehicle-id")),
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
            int_arg("--hire-id", required=True),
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
        (int_arg("--hire-id", required=True),),
    ),
    (
        "due",
        "inspections due or overdue",
        (
            as_of_arg(),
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


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("crew", "add"): lambda db, a, actor: create_crew(
        db, actor=actor(a), name=a.name, members=_parse_members(a.member), notes=a.notes
    ),
    ("crew", "list"): bind(list_crews),
    ("crew", "member-add"): bind(
        add_crew_member,
        optional_money_params=("hourly_rate_cents",),
        rename={"hourly_rate_cents": "hourly_rate"},
    ),
    ("crew", "member-rate"): bind(
        set_member_rate,
        money=("hourly_rate_cents",),
        rename={"hourly_rate_cents": "hourly_rate"},
    ),
    ("crew", "members"): bind(list_members),
    ("vehicle", "add"): bind(create_vehicle),
    ("vehicle", "list"): bind(list_vehicles),
    ("job", "schedule"): bind(
        schedule_job,
        required_dates=("scheduled_date",),
        rename={"scheduled_date": "date", "start_time": "start", "end_time": "end"},
    ),
    ("job", "list"): bind(list_jobs, dates=("date_from", "date_to")),
    ("job", "show"): bind(get_job),
    ("job", "reschedule"): bind(
        reschedule_job,
        required_dates=("scheduled_date",),
        rename={"scheduled_date": "date", "start_time": "start", "end_time": "end"},
    ),
    ("job", "cancel"): bind(cancel_job),
    ("job", "start"): bind(start_job),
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
    ("inspection", "list"): bind(list_inspections),
    ("inspection", "due"): bind(inspection_due, today_dates=("as_of",)),
    ("report", "jobs-overdue"): bind(overdue_jobs, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("crew", "manage scaffolding crews", _CREW_COMMANDS),
        ("vehicle", "manage vehicles", _VEHICLE_COMMANDS),
        ("job", "schedule and run jobs", _JOB_COMMANDS),
        ("inspection", "statutory scaffold inspections", _INSPECTION_COMMANDS),
    ),
    reports=None,
    handlers=_HANDLERS,
)

"""CLI commands for maintenance schedules, service records and due reports."""

from __future__ import annotations

from standfast.analytics.maintenance import maintenance_due
from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.maintenance import (
    create_maintenance_schedule,
    get_maintenance_schedule,
    list_maintenance_schedules,
    list_service_records,
    record_service,
    set_maintenance_schedule_status,
)

_ID = id_arg("schedule_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a service schedule",
        (
            text_arg("--service", required=True),
            int_arg("--vehicle-id"),
            text_arg("--equipment"),
            int_arg("--yard-id"),
            ("--safety-critical", {"action": "store_true"}),
            int_arg("--interval-days"),
            int_arg("--interval-km"),
            ("--last-done", {"help": "last service date, ISO date"}),
            int_arg("--last-done-km"),
            ("--next-due", {"help": "next due date"}),
            int_arg("--next-due-km"),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list maintenance schedules",
        (
            ("--status", {"choices": ["active", "inactive"]}),
            int_arg("--vehicle-id"),
            ("--safety-critical", {"action": "store_true"}),
        ),
    ),
    ("show", "show a schedule with its service records", (_ID,)),
    (
        "status",
        "activate or deactivate a schedule",
        (_ID, ("status", {"choices": ["active", "inactive"]})),
    ),
    (
        "service",
        "record a completed service",
        (
            _ID,
            ("--date", {"required": True, "help": "serviced date, ISO date"}),
            text_arg("--performed-by", required=True),
            int_arg("--odometer-km"),
            ("--cost", {"default": "0", "help": "decimal amount"}),
            text_arg("--notes"),
        ),
    ),
    ("records", "service records for a schedule", (_ID,)),
    (
        "due",
        "overdue and soon-due services",
        (
            as_of_arg(),
            int_arg("--within-days", default=30),
            int_arg("--within-km", default=1000),
            ("--all", {"action": "store_true", "help": "include healthy schedules"}),
        ),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("maintenance", "add"): bind(
        create_maintenance_schedule,
        dates=("last_done_on", "next_due_on"),
        rename={
            "service_kind": "service",
            "equipment_name": "equipment",
            "last_done_on": "last_done",
            "next_due_on": "next_due",
        },
    ),
    ("maintenance", "list"): bind(
        list_maintenance_schedules,
        transforms={"safety_critical": lambda v: True if v else None},
    ),
    ("maintenance", "show"): bind(get_maintenance_schedule),
    ("maintenance", "status"): bind(set_maintenance_schedule_status),
    ("maintenance", "service"): bind(
        record_service,
        required_dates=("serviced_on",),
        money=("cost_cents",),
        rename={"serviced_on": "date", "cost_cents": "cost"},
    ),
    ("maintenance", "records"): bind(list_service_records),
    ("maintenance", "due"): bind(maintenance_due, dates=("as_of",), rename={"include_all": "all"}),
}

register, register_reports, dispatch = cli_module(
    groups=(("maintenance", "vehicle and equipment maintenance", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)

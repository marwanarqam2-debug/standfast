"""CLI commands for fleet inspections, defects and licences."""

from __future__ import annotations

from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    optional_date,
    reason_arg,
    text_arg,
)
from standfast.errors import ValidationError
from standfast.fleet import (
    DEFECT_STATUSES,
    INSPECTION_RESULTS,
    LICENCE_CATEGORIES,
    LICENCE_STATUSES,
    SEVERITIES,
    link_defect_maintenance,
    list_defects,
    list_inspections,
    list_licences,
    record_inspection,
    record_licence,
    rectify_defect,
    revoke_licence,
)
from standfast.fleet_reports import (
    defect_report,
    inspection_age_report,
    licence_report,
    vehicle_cost_report,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "inspect",
        "record a vehicle inspection (repeat --defect item|severity|description)",
        (
            int_arg("--vehicle-id", required=True),
            text_arg("--inspector", required=True),
            ("--defect", {"action": "append", "default": []}),
            ("--inspected-on", _DATE),
            int_arg("--odometer-km"),
            ("--notes", {}),
        ),
    ),
    (
        "inspections",
        "list vehicle inspections",
        (int_arg("--vehicle-id"), ("--result", {"choices": list(INSPECTION_RESULTS)})),
    ),
    (
        "defects",
        "list vehicle defects",
        (
            int_arg("--vehicle-id"),
            ("--status", {"choices": list(DEFECT_STATUSES)}),
            ("--severity", {"choices": list(SEVERITIES)}),
        ),
    ),
    (
        "defect-link",
        "link an open defect to a maintenance schedule",
        (id_arg("defect_id"), int_arg("--maintenance-schedule-id", required=True)),
    ),
    (
        "defect-rectify",
        "mark a defect rectified",
        (
            id_arg("defect_id"),
            text_arg("--rectified-by", required=True),
            ("--rectified-on", _DATE),
            ("--notes", {}),
        ),
    ),
    (
        "licence-add",
        "record a driver licence",
        (
            int_arg("--member-id", required=True),
            ("--category", {"choices": list(LICENCE_CATEGORIES), "required": True}),
            text_arg("--licence-number", required=True),
            ("--issued-on", {"required": True, **_DATE}),
            ("--expires-on", {"required": True, **_DATE}),
            ("--notes", {}),
        ),
    ),
    (
        "licences",
        "list driver licences",
        (int_arg("--member-id"), ("--status", {"choices": list(LICENCE_STATUSES)})),
    ),
    ("licence-revoke", "revoke a driver licence", (id_arg("licence_id"), reason_arg())),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "vehicle-cost",
        "fuel + maintenance + depreciation per vehicle",
        (
            ("--period-start", {"required": True, **_DATE}),
            ("--period-end", {"required": True, **_DATE}),
        ),
    ),
    ("licences", "driver licence states and gaps", (as_of_arg(),)),
    ("vehicle-defects", "open vehicle defects by severity and age", (as_of_arg(),)),
    ("inspection-age", "last vehicle inspection age per vehicle", (as_of_arg(),)),
)


def _inspect(db: Any, args: Any, actor: Any) -> Any:
    defects: list[tuple[str, str, str]] = []
    for raw in args.defect:
        parts = [part.strip() for part in str(raw).split("|", 2)]
        if len(parts) != 3 or not all(parts):
            raise ValidationError(
                f"defect must be item|severity|description: {raw!r}",
                code="defect_format_invalid",
            )
        defects.append((parts[0], parts[1], parts[2]))
    return record_inspection(
        db,
        actor=actor(args),
        vehicle_id=args.vehicle_id,
        inspector=args.inspector,
        defects=defects,
        inspected_on=optional_date(args.inspected_on, "inspected on"),
        odometer_km=args.odometer_km,
        notes=args.notes,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("fleet", "inspect"): _inspect,
    ("fleet", "inspections"): bind(list_inspections),
    ("fleet", "defects"): bind(list_defects),
    ("fleet", "defect-link"): bind(link_defect_maintenance),
    ("fleet", "defect-rectify"): bind(rectify_defect, dates=("rectified_on",)),
    ("fleet", "licence-add"): bind(record_licence, required_dates=("issued_on", "expires_on")),
    ("fleet", "licences"): bind(list_licences),
    ("fleet", "licence-revoke"): bind(revoke_licence),
    ("report", "vehicle-cost"): bind(
        vehicle_cost_report, required_dates=("period_start", "period_end")
    ),
    ("report", "licences"): bind(licence_report, dates=("as_of",)),
    ("report", "vehicle-defects"): bind(defect_report, dates=("as_of",)),
    ("report", "inspection-age"): bind(inspection_age_report, dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("fleet", "vehicle inspections, defects and driver licences", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

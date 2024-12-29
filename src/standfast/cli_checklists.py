"""CLI commands for inspection checklists."""

from __future__ import annotations

from standfast.checklist_reports import trend_by_customer, trend_by_item, trend_by_site
from standfast.checklists import (
    CHECKLIST_STATUSES,
    OUTCOMES,
    TEMPLATE_STATUSES,
    abandon_checklist,
    add_item,
    complete_checklist,
    create_template,
    get_checklist,
    get_template,
    install_standard_template,
    list_checklists,
    list_templates,
    record_result,
    retire_template,
    start_checklist,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.inspections import DEFECT_SEVERITIES

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "template-add",
        "create a checklist template",
        (text_arg("--code", required=True), text_arg("--name", required=True), ("--notes", {})),
    ),
    ("template-standard", "install the standard scaffold checklist (idempotent)", ()),
    (
        "template-list",
        "list checklist templates",
        (("--status", {"choices": list(TEMPLATE_STATUSES)}),),
    ),
    ("template-show", "show one template with its items", (id_arg("template_id"),)),
    (
        "item-add",
        "append an item to a template",
        (
            id_arg("template_id"),
            text_arg("--prompt", required=True),
            ("--severity", {"choices": list(DEFECT_SEVERITIES), "default": "major"}),
            ("--guidance", {}),
        ),
    ),
    ("template-retire", "retire a template", (id_arg("template_id"),)),
    (
        "start",
        "start a checklist against an on-hire hire",
        (
            int_arg("--template-id", required=True),
            int_arg("--hire-id", required=True),
            ("--started-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    (
        "list",
        "list checklist inspections",
        (
            ("--status", {"choices": list(CHECKLIST_STATUSES)}),
            int_arg("--hire-id"),
        ),
    ),
    ("show", "show one checklist with per-item results", (id_arg("checklist_id"),)),
    (
        "result",
        "record one item outcome (photo is a path reference only)",
        (
            id_arg("checklist_id"),
            int_arg("--sequence", required=True),
            ("--outcome", {"choices": list(OUTCOMES), "required": True}),
            ("--photo-path", {}),
            ("--notes", {}),
        ),
    ),
    (
        "complete",
        "complete a checklist and record the statutory inspection",
        (
            id_arg("checklist_id"),
            ("--completed-on", {"required": True, "help": "ISO date"}),
            ("--notes", {}),
        ),
    ),
    ("abandon", "abandon an in-progress checklist", (id_arg("checklist_id"), reason_arg())),
    ("trend-items", "failure rate per checklist item", (("--since", {"help": "ISO date"}),)),
    ("trend-customers", "checklist results by customer", (("--since", {"help": "ISO date"}),)),
    ("trend-sites", "checklist results by site", (("--since", {"help": "ISO date"}),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("checklist", "template-add"): bind(create_template),
    ("checklist", "template-standard"): bind(install_standard_template),
    ("checklist", "template-list"): bind(list_templates),
    ("checklist", "template-show"): bind(get_template),
    ("checklist", "item-add"): bind(add_item),
    ("checklist", "template-retire"): bind(retire_template),
    ("checklist", "start"): bind(start_checklist, required_dates=("started_on",)),
    ("checklist", "list"): bind(list_checklists),
    ("checklist", "show"): bind(get_checklist),
    ("checklist", "result"): bind(record_result),
    ("checklist", "complete"): bind(complete_checklist, required_dates=("completed_on",)),
    ("checklist", "abandon"): bind(abandon_checklist),
    ("checklist", "trend-items"): bind(trend_by_item, dates=("since",)),
    ("checklist", "trend-customers"): bind(trend_by_customer, dates=("since",)),
    ("checklist", "trend-sites"): bind(trend_by_site, dates=("since",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("checklist", "inspection checklists", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)

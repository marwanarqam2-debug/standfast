"""CLI commands for subcontractor depth: rates, capacity, defects.

Split from :mod:`standfast.cli_subcontractors` at the depth seam;
the subcontractor group merges these commands and handlers with
the core firm/work-order/invoice ones.
"""

from __future__ import annotations

from standfast.cli_args import CommandSpec, Handler, bind, id_arg, int_arg, text_arg
from standfast.subcontractor_capacity import capacity_calendar, set_capacity
from standfast.subcontractor_depth import (
    DEFECT_SEVERITIES,
    DEFECT_STATUSES,
    RATE_KINDS,
    RATE_STATUSES,
    add_rate,
    issue_from_rate,
    list_defects,
    list_rates,
    raise_defect,
    rate_expiry_report,
    rate_lookup,
    resolve_defect,
    retire_rate,
)
from standfast.subcontractor_scorecard import preferred_suppliers, subcontractor_scorecard

DEPTH_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "rate-add",
        "add a framework rate with a validity window",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            text_arg("--description", required=True),
            ("--rate", {"required": True, "help": "decimal amount"}),
            ("--valid-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--valid-to", {"help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "rates",
        "list framework rates",
        (
            int_arg("--subcontractor-id"),
            ("--status", {"choices": list(RATE_STATUSES)}),
            ("--rate-kind", {"choices": list(RATE_KINDS)}),
        ),
    ),
    ("rate-retire", "retire a framework rate", (id_arg("rate_id"),)),
    (
        "rate-lookup",
        "the framework rate covering a date",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            ("--on-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            text_arg("--description"),
        ),
    ),
    (
        "capacity-set",
        "state crews available on a date",
        (
            int_arg("--subcontractor-id", required=True),
            ("--capacity-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--crews-available", required=True),
            text_arg("--notes"),
        ),
    ),
    (
        "capacity",
        "capacity calendar beside issued work",
        (
            ("--date-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--date-to", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "defect-raise",
        "raise a defect against a work order",
        (
            int_arg("--work-order-id", required=True),
            ("--severity", {"choices": list(DEFECT_SEVERITIES), "required": True}),
            text_arg("--description", required=True),
            ("--raised-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "defect-resolve",
        "resolve a defect with a stated resolution",
        (
            id_arg("defect_id"),
            ("--resolved-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
            text_arg("--resolution", required=True),
        ),
    ),
    (
        "defects",
        "list subcontractor defects",
        (
            int_arg("--subcontractor-id"),
            ("--status", {"choices": list(DEFECT_STATUSES)}),
            ("--severity", {"choices": list(DEFECT_SEVERITIES)}),
        ),
    ),
    (
        "issue-from-rate",
        "issue a work order priced from the framework rate",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            text_arg("--description", required=True),
            int_arg("--quantity", required=True),
            ("--scheduled-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--hire-id"),
            int_arg("--job-id"),
            text_arg("--work-description"),
        ),
    ),
    (
        "rate-expiry",
        "framework rates expiring or expired",
        (("--as-of", {"help": "ISO date (default: today)"}), int_arg("--within-days", default=30)),
    ),
    ("scorecard", "performance scorecard for one firm", (id_arg("subcontractor_id"),)),
    ("preferred", "preferred suppliers ranked by score", (text_arg("--trade"),)),
)

DEPTH_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("subcontractor", "rate-add"): bind(
        add_rate,
        required_dates=("valid_from",),
        dates=("valid_to",),
        money=("rate_cents",),
        rename={"rate_cents": "rate"},
    ),
    ("subcontractor", "rates"): bind(list_rates),
    ("subcontractor", "rate-retire"): bind(retire_rate),
    ("subcontractor", "rate-lookup"): bind(rate_lookup, required_dates=("on_date",)),
    ("subcontractor", "capacity-set"): bind(set_capacity, required_dates=("capacity_date",)),
    ("subcontractor", "capacity"): bind(capacity_calendar, required_dates=("date_from", "date_to")),
    ("subcontractor", "defect-raise"): bind(raise_defect, required_dates=("raised_on",)),
    ("subcontractor", "defect-resolve"): bind(resolve_defect, required_dates=("resolved_on",)),
    ("subcontractor", "defects"): bind(list_defects),
    ("subcontractor", "issue-from-rate"): bind(issue_from_rate, required_dates=("scheduled_date",)),
    ("subcontractor", "rate-expiry"): bind(rate_expiry_report, today_dates=("as_of",)),
    ("subcontractor", "scorecard"): bind(subcontractor_scorecard),
    ("subcontractor", "preferred"): bind(preferred_suppliers),
}

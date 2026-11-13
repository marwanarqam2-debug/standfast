"""CLI commands for component lifecycle."""

from __future__ import annotations

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
    CommandSpec,
    Handler,
    bind,
    cli_module,
    int_arg,
    text_arg,
)
from standfast.lifecycle import (
    EVENT_KINDS,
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

_AS_OF = ("--as-of", {"help": "ISO date (default today)"})
_SKU = text_arg("--sku", required=True)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record a lifecycle event for a component line",
        (
            _SKU,
            ("--kind", {"required": True, "choices": list(EVENT_KINDS)}),
            int_arg("--quantity", required=True),
            ("--occurred-on", REQUIRED_DATE_KWARGS),
            int_arg("--unit-cost-cents"),
            text_arg("--supplier-name"),
            text_arg("--notes"),
        ),
    ),
    (
        "events",
        "list lifecycle events, newest history last",
        (
            text_arg("--sku"),
            ("--kind", {"choices": list(EVENT_KINDS)}),
            int_arg("--limit", default=200),
        ),
    ),
    ("show", "one component line's lifecycle record", (_SKU,)),
    (
        "set-life",
        "set expected life years for a line (0 clears to unrecorded)",
        (_SKU, int_arg("--years", required=True)),
    ),
    ("age-profile", "every line aged against its expected life", (_AS_OF,)),
    ("remaining", "calendar and wear-adjusted remaining life", (_AS_OF,)),
    (
        "forecast",
        "replacement capital by year",
        (_AS_OF, int_arg("--years", default=5)),
    ),
    ("summary", "headline lifecycle counts and capital at risk", (_AS_OF,)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("lifecycle", "record"): bind(record_lifecycle_event, required_dates=("occurred_on",)),
    ("lifecycle", "events"): bind(list_lifecycle_events),
    ("lifecycle", "show"): bind(component_lifecycle),
    ("lifecycle", "set-life"): bind(set_expected_life),
    ("lifecycle", "age-profile"): bind(age_profile, today_dates=("as_of",)),
    ("lifecycle", "remaining"): bind(remaining_life, today_dates=("as_of",)),
    ("lifecycle", "forecast"): bind(replacement_forecast, today_dates=("as_of",)),
    ("lifecycle", "summary"): bind(lifecycle_summary, today_dates=("as_of",)),
    ("report", "lifecycle-age"): bind(age_profile, today_dates=("as_of",)),
    ("report", "lifecycle-forecast"): bind(replacement_forecast, today_dates=("as_of",)),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("lifecycle-age", "component age profile against expected life", (_AS_OF,)),
    (
        "lifecycle-forecast",
        "replacement capital forecast by year",
        (_AS_OF, int_arg("--years", default=5)),
    ),
)

register, register_reports, dispatch = cli_module(
    groups=(("lifecycle", "component lifecycle", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

"""CLI commands for weather planning (the ``weather-plan`` group).

The ``weather`` group already records time lost to weather;
planning records live under ``weather-plan`` so neither meaning is
stretched.
"""

from __future__ import annotations

from standfast.cli_args import CommandSpec, Handler, bind, cli_module, id_arg, int_arg, text_arg
from standfast.weather import (
    WEATHER_CONDITIONS,
    WEATHER_KINDS,
    WEATHER_STATUSES,
    get_weather,
    list_weather,
    record_weather,
    weather_for_date,
)
from standfast.weather_reports import (
    apply_postponement,
    job_weather_risk,
    postponement_suggestion,
    weather_coverage,
    weather_lost_time_report,
)

_RANGE_ARGS = (
    ("--date-from", {"required": True, "help": "ISO date"}),
    ("--date-to", {"required": True, "help": "ISO date"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record a manual observation or forecast (supersedes the active one)",
        (
            ("--kind", {"choices": list(WEATHER_KINDS), "required": True}),
            ("--valid-date", {"required": True, "help": "ISO date"}),
            ("--condition", {"choices": list(WEATHER_CONDITIONS), "required": True}),
            int_arg("--wind-kmh", required=True),
            int_arg("--gust-kmh", required=True),
            int_arg("--rain-mm", default=0),
            int_arg("--temperature-c"),
            int_arg("--site-id"),
            ("--source", {"default": "manual", "help": "where the reading came from"}),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list weather records",
        (
            ("--kind", {"choices": list(WEATHER_KINDS)}),
            ("--status", {"choices": list(WEATHER_STATUSES)}),
            int_arg("--site-id"),
            ("--date-from", {"help": "ISO date"}),
            ("--date-to", {"help": "ISO date"}),
        ),
    ),
    ("show", "show one weather record", (id_arg("weather_id"),)),
    (
        "for-date",
        "the applicable record for a date (unknown is not safe)",
        (
            ("--on-date", {"required": True, "help": "ISO date"}),
            int_arg("--site-id"),
            ("--kind", {"choices": list(WEATHER_KINDS), "default": "forecast"}),
        ),
    ),
    ("risk", "scheduled jobs with derived weather risk", _RANGE_ARGS),
    (
        "postpone",
        "suggest a later clear date for one at-risk job",
        (id_arg("job_id"), int_arg("--horizon-days", default=14)),
    ),
    ("lost-time", "weather delay minutes beside breach days", _RANGE_ARGS),
    (
        "coverage",
        "forecast coverage and gaps for the coming days",
        (("--as-of", {"help": "ISO date (default: today)"}), int_arg("--days", default=14)),
    ),
    (
        "apply-postpone",
        "move an at-risk job to the first clear forecast date",
        (id_arg("job_id"), int_arg("--horizon-days", default=14)),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("weather-plan", "record"): bind(record_weather, required_dates=("valid_date",)),
    ("weather-plan", "list"): bind(list_weather, dates=("date_from", "date_to")),
    ("weather-plan", "show"): bind(get_weather),
    ("weather-plan", "for-date"): bind(weather_for_date, required_dates=("on_date",)),
    ("weather-plan", "risk"): bind(job_weather_risk, required_dates=("date_from", "date_to")),
    ("weather-plan", "postpone"): bind(postponement_suggestion),
    ("weather-plan", "coverage"): bind(weather_coverage, today_dates=("as_of",)),
    ("weather-plan", "apply-postpone"): bind(apply_postponement),
    ("weather-plan", "lost-time"): bind(
        weather_lost_time_report, required_dates=("date_from", "date_to")
    ),
}

register, register_reports, dispatch = cli_module(
    groups=(("weather-plan", "weather planning records and risk", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)

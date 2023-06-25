"""Declarative command specs for site operations CLI groups."""

from __future__ import annotations

import argparse

from standfast.cli_args import add_group, add_reports
from standfast.site_access import ACCESS_KINDS
from standfast.site_snags import SNAG_SEVERITIES, SNAG_STATUSES, WEATHER_CONDITIONS
from standfast.site_talks import DIARY_CATEGORIES


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    i = {"type": int}
    ir = {"type": int, "required": True}
    r = {"required": True}
    d = {"required": True, "help": "ISO YYYY-MM-DD"}
    as_of = {"help": "ISO YYYY-MM-DD (default: today)"}
    on = ("--on", d)
    reason = ("--reason", r)
    add_group(
        sub,
        "induction",
        "site inductions for crew members",
        (
            (
                "record",
                "record a site induction",
                (
                    ("--site-id", ir),
                    ("--member-id", ir),
                    ("--inducted", d),
                    ("--expires", d),
                    ("--by", {"required": True, "help": "who gave the induction"}),
                    ("--reference", {}),
                ),
            ),
            ("show", "show an induction", (("induction_id", i), ("--as-of", as_of))),
            (
                "list",
                "list inductions",
                (("--site-id", i), ("--member-id", i), ("--as-of", as_of)),
            ),
            ("revoke", "revoke an induction", (("induction_id", i), on, reason)),
            (
                "renew",
                "renew an induction without a gap",
                (
                    ("induction_id", i),
                    ("--expires", d),
                    ("--by", {"required": True, "help": "who gave the induction"}),
                ),
            ),
            (
                "check-crew",
                "is a crew inducted for a site?",
                (("--site-id", ir), ("--crew-id", ir), ("--date", as_of)),
            ),
        ),
    )
    add_group(
        sub,
        "access",
        "site keys, fobs and passes",
        (
            (
                "register",
                "register an access item",
                (
                    ("--site-id", ir),
                    ("--kind", {"choices": list(ACCESS_KINDS), "required": True}),
                    ("--label", r),
                    ("--reference", {}),
                    ("--notes", {}),
                ),
            ),
            ("show", "show an access item", (("item_id", i),)),
            (
                "list",
                "list access items",
                (("--site-id", i), ("--as-of", as_of)),
            ),
            (
                "issue",
                "issue an item to a crew member",
                (
                    ("item_id", i),
                    ("--member-id", ir),
                    on,
                    ("--due-back", {"help": "ISO YYYY-MM-DD"}),
                ),
            ),
            ("return", "record an item returned", (("item_id", i), on)),
            ("lost", "record an item lost", (("item_id", i), on, reason)),
        ),
    )
    add_group(
        sub,
        "toolbox",
        "toolbox talks",
        (
            (
                "record",
                "record a toolbox talk",
                (
                    ("--date", d),
                    ("--topic", r),
                    ("--presenter", r),
                    (
                        "--attendees",
                        {"required": True, "help": "comma-separated member ids"},
                    ),
                    ("--site-id", i),
                    ("--job-id", i),
                    ("--notes", {}),
                ),
            ),
            ("show", "show a toolbox talk", (("talk_id", i),)),
            (
                "list",
                "list toolbox talks",
                (("--site-id", i), ("--member-id", i)),
            ),
        ),
    )
    add_group(
        sub,
        "diary",
        "site diary entries",
        (
            (
                "add",
                "add a diary entry",
                (
                    ("--site-id", ir),
                    ("--date", d),
                    ("--entry", r),
                    (
                        "--category",
                        {"choices": list(DIARY_CATEGORIES), "default": "general"},
                    ),
                    ("--hire-id", i),
                    ("--job-id", i),
                ),
            ),
            (
                "list",
                "list diary entries",
                (
                    ("--site-id", i),
                    ("--hire-id", i),
                    ("--category", {"choices": list(DIARY_CATEGORIES)}),
                ),
            ),
        ),
    )
    add_group(
        sub,
        "weather",
        "weather delays",
        (
            (
                "record",
                "record time lost to weather",
                (
                    ("--job-id", ir),
                    ("--date", d),
                    (
                        "--condition",
                        {"choices": list(WEATHER_CONDITIONS), "required": True},
                    ),
                    ("--lost-minutes", ir),
                    ("--notes", {}),
                ),
            ),
            ("list", "list weather delays", (("--job-id", i),)),
            ("apply", "move the job by the lost time", (("delay_id", i),)),
        ),
    )
    snag_transition = (("snag_id", i), on)
    add_group(
        sub,
        "snag",
        "snagging / punch list",
        (
            (
                "raise",
                "raise a snag on a hire",
                (
                    ("--hire-id", ir),
                    ("--title", r),
                    on,
                    (
                        "--severity",
                        {"choices": list(SNAG_SEVERITIES), "default": "minor"},
                    ),
                    ("--description", {}),
                    ("--due", {"help": "ISO YYYY-MM-DD"}),
                    ("--assigned-to", {}),
                ),
            ),
            ("show", "show a snag", (("snag_id", i),)),
            (
                "list",
                "list snags",
                (
                    ("--hire-id", i),
                    ("--status", {"choices": list(SNAG_STATUSES)}),
                    ("--as-of", as_of),
                ),
            ),
            ("start", "start rectifying a snag", snag_transition),
            (
                "rectify",
                "mark a snag rectified",
                (*snag_transition, ("--notes", {})),
            ),
            (
                "verify",
                "verify a rectified snag (not the rectifier)",
                snag_transition,
            ),
            ("reopen", "reopen a snag", snag_transition),
            ("reject", "reject a snag with a reason", (*snag_transition, reason)),
        ),
    )


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(
        report,
        (
            (
                "induction-expiry",
                "inductions expiring soon",
                (
                    ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
                    ("--within-days", {"type": int, "default": 30}),
                ),
            ),
            (
                "access-overdue",
                "access items overdue back",
                (("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),),
            ),
            (
                "weather-delays",
                "time lost to weather",
                (
                    (
                        "--from",
                        {
                            "dest": "date_from",
                            "required": True,
                            "help": "ISO YYYY-MM-DD",
                        },
                    ),
                    (
                        "--to",
                        {"dest": "date_to", "required": True, "help": "ISO YYYY-MM-DD"},
                    ),
                ),
            ),
            (
                "toolbox-attendance",
                "talks attended per crew member",
                (
                    (
                        "--from",
                        {
                            "dest": "date_from",
                            "required": True,
                            "help": "ISO YYYY-MM-DD",
                        },
                    ),
                    (
                        "--to",
                        {"dest": "date_to", "required": True, "help": "ISO YYYY-MM-DD"},
                    ),
                ),
            ),
            (
                "snags",
                "snag counts and overdue list",
                (("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),),
            ),
        ),
    )

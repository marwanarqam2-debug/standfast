"""Declarative command specs for site operations CLI groups."""

from __future__ import annotations

from standfast.cli_args import CommandSpec, GroupSpec, int_arg
from standfast.site_access import ACCESS_KINDS
from standfast.site_snags import SNAG_SEVERITIES, SNAG_STATUSES, WEATHER_CONDITIONS
from standfast.site_talks import DIARY_CATEGORIES

_I = {"type": int}
_IR = {"type": int, "required": True}
_R = {"required": True}
_D = {"required": True, "help": "ISO YYYY-MM-DD"}
_AS_OF = {"help": "ISO YYYY-MM-DD (default: today)"}
_ON = ("--on", _D)
_REASON = ("--reason", _R)
_SNAG_TRANSITION = (("snag_id", _I), _ON)

GROUPS: tuple[GroupSpec, ...] = (
    (
        "induction",
        "site inductions for crew members",
        (
            (
                "record",
                "record a site induction",
                (
                    ("--site-id", _IR),
                    ("--member-id", _IR),
                    ("--inducted", _D),
                    ("--expires", _D),
                    ("--by", {"required": True, "help": "who gave the induction"}),
                    ("--reference", {}),
                ),
            ),
            ("show", "show an induction", (("induction_id", _I), ("--as-of", _AS_OF))),
            (
                "list",
                "list inductions",
                (("--site-id", _I), ("--member-id", _I), ("--as-of", _AS_OF)),
            ),
            ("revoke", "revoke an induction", (("induction_id", _I), _ON, _REASON)),
            (
                "renew",
                "renew an induction without a gap",
                (
                    ("induction_id", _I),
                    ("--expires", _D),
                    ("--by", {"required": True, "help": "who gave the induction"}),
                ),
            ),
            (
                "check-crew",
                "is a crew inducted for a site?",
                (("--site-id", _IR), ("--crew-id", _IR), ("--date", _AS_OF)),
            ),
        ),
    ),
    (
        "access",
        "site keys, fobs and passes",
        (
            (
                "register",
                "register an access item",
                (
                    ("--site-id", _IR),
                    ("--kind", {"choices": list(ACCESS_KINDS), "required": True}),
                    ("--label", _R),
                    ("--reference", {}),
                    ("--notes", {}),
                ),
            ),
            ("show", "show an access item", (("item_id", _I),)),
            (
                "list",
                "list access items",
                (("--site-id", _I), ("--as-of", _AS_OF)),
            ),
            (
                "issue",
                "issue an item to a crew member",
                (
                    ("item_id", _I),
                    ("--member-id", _IR),
                    _ON,
                    ("--due-back", {"help": "ISO YYYY-MM-DD"}),
                ),
            ),
            ("return", "record an item returned", (("item_id", _I), _ON)),
            ("lost", "record an item lost", (("item_id", _I), _ON, _REASON)),
        ),
    ),
    (
        "toolbox",
        "toolbox talks",
        (
            (
                "record",
                "record a toolbox talk",
                (
                    ("--date", _D),
                    ("--topic", _R),
                    ("--presenter", _R),
                    (
                        "--attendees",
                        {"required": True, "help": "comma-separated member ids"},
                    ),
                    ("--site-id", _I),
                    ("--job-id", _I),
                    ("--notes", {}),
                ),
            ),
            ("show", "show a toolbox talk", (("talk_id", _I),)),
            (
                "list",
                "list toolbox talks",
                (("--site-id", _I), ("--member-id", _I)),
            ),
        ),
    ),
    (
        "diary",
        "site diary entries",
        (
            (
                "add",
                "add a diary entry",
                (
                    ("--site-id", _IR),
                    ("--date", _D),
                    ("--entry", _R),
                    (
                        "--category",
                        {"choices": list(DIARY_CATEGORIES), "default": "general"},
                    ),
                    ("--hire-id", _I),
                    ("--job-id", _I),
                ),
            ),
            (
                "list",
                "list diary entries",
                (
                    ("--site-id", _I),
                    ("--hire-id", _I),
                    ("--category", {"choices": list(DIARY_CATEGORIES)}),
                ),
            ),
        ),
    ),
    (
        "weather",
        "weather delays",
        (
            (
                "record",
                "record time lost to weather",
                (
                    ("--job-id", _IR),
                    ("--date", _D),
                    (
                        "--condition",
                        {"choices": list(WEATHER_CONDITIONS), "required": True},
                    ),
                    ("--lost-minutes", _IR),
                    ("--notes", {}),
                ),
            ),
            ("list", "list weather delays", (("--job-id", _I),)),
            ("apply", "move the job by the lost time", (("delay_id", _I),)),
        ),
    ),
    (
        "snag",
        "snagging / punch list",
        (
            (
                "raise",
                "raise a snag on a hire",
                (
                    ("--hire-id", _IR),
                    ("--title", _R),
                    _ON,
                    (
                        "--severity",
                        {"choices": list(SNAG_SEVERITIES), "default": "minor"},
                    ),
                    ("--description", {}),
                    ("--due", {"help": "ISO YYYY-MM-DD"}),
                    ("--assigned-to", {}),
                ),
            ),
            ("show", "show a snag", (("snag_id", _I),)),
            (
                "list",
                "list snags",
                (
                    ("--hire-id", _I),
                    ("--status", {"choices": list(SNAG_STATUSES)}),
                    ("--as-of", _AS_OF),
                ),
            ),
            ("start", "start rectifying a snag", _SNAG_TRANSITION),
            (
                "rectify",
                "mark a snag rectified",
                (*_SNAG_TRANSITION, ("--notes", {})),
            ),
            (
                "verify",
                "verify a rectified snag (not the rectifier)",
                _SNAG_TRANSITION,
            ),
            ("reopen", "reopen a snag", _SNAG_TRANSITION),
            ("reject", "reject a snag with a reason", (*_SNAG_TRANSITION, _REASON)),
        ),
    ),
)

REPORTS: tuple[CommandSpec, ...] = (
    (
        "induction-expiry",
        "inductions expiring soon",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            int_arg("--within-days", default=30),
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
)

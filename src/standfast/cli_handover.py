"""CLI commands for handover certificates."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.handover import (
    HANDOVER_STATUSES,
    ISSUER_ROLES,
    RECEIVER_ROLES,
    create_handover_draft,
    get_handover,
    handover_expiring,
    handover_summary,
    issue_handover,
    list_handovers,
    live_handover,
    revoke_handover,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "draft",
        "open a draft handover certificate against a live hire",
        (int_arg("--hire-id", required=True), int_arg("--tag-id"), ("--notes", {})),
    ),
    (
        "list",
        "list handover certificates",
        ((("--status", {"choices": list(HANDOVER_STATUSES)})), int_arg("--hire-id"), as_of_arg()),
    ),
    ("show", "show one handover certificate", (id_arg("certificate_id"), as_of_arg())),
    (
        "issue",
        "sign a draft over, gated on tag and inspection state",
        (
            id_arg("certificate_id"),
            text_arg("--issuer-name", required=True),
            ("--issuer-role", {"required": True, "choices": list(ISSUER_ROLES)}),
            text_arg("--receiver-name", required=True),
            ("--receiver-role", {"required": True, "choices": list(RECEIVER_ROLES)}),
            ("--issued-on", _DATE),
            ("--accepted-on", _DATE),
        ),
    ),
    (
        "revoke",
        "withdraw an issued certificate with a reason",
        (id_arg("certificate_id"), reason_arg(), ("--revoked-on", _DATE)),
    ),
    (
        "live",
        "the hire's live certificate, or a stated absence",
        (int_arg("--hire-id", required=True), as_of_arg()),
    ),
    (
        "expiring",
        "issued certificates expiring within the window",
        (as_of_arg(), int_arg("--within-days", default=7)),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("handover-summary", "certificates by derived state and uncovered hires", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("handover", "draft"): bind(create_handover_draft),
    ("handover", "list"): bind(list_handovers, today_dates=("as_of",)),
    ("handover", "show"): bind(get_handover, today_dates=("as_of",)),
    ("handover", "issue"): bind(issue_handover, today_dates=("issued_on",), dates=("accepted_on",)),
    ("handover", "revoke"): bind(revoke_handover, today_dates=("revoked_on",)),
    ("handover", "live"): bind(live_handover, today_dates=("as_of",)),
    ("handover", "expiring"): bind(handover_expiring, today_dates=("as_of",)),
    ("report", "handover-summary"): bind(handover_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("handover", "handover certificates", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

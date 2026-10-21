"""CLI commands for incident investigations."""

from __future__ import annotations

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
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
from standfast.investigation_actions import (
    RECOMMENDATION_PRIORITIES,
    RECOMMENDATION_STATUSES,
    add_recommendation,
    convert_recommendation,
    list_recommendations,
    reject_recommendation,
)
from standfast.investigation_reports import (
    investigation_ageing,
    investigation_summary,
    root_cause_report,
)
from standfast.investigations import (
    EVIDENCE_KINDS,
    INVESTIGATION_STATUSES,
    ROOT_CAUSE_CATEGORIES,
    add_evidence,
    cancel_investigation,
    conclude_investigation,
    get_investigation,
    list_investigations,
    open_investigation,
    sign_off_investigation,
)

_ID = id_arg("investigation_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "open",
        "open an investigation on a live incident",
        (
            int_arg("--incident-id", required=True),
            text_arg("--title", required=True),
            text_arg("--lead-investigator", required=True),
            ("--opened-on", REQUIRED_DATE_KWARGS),
            ("--due-on", REQUIRED_DATE_KWARGS),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list investigations with overdue flags",
        (
            ("--status", {"choices": list(INVESTIGATION_STATUSES)}),
            int_arg("--incident-id"),
            text_arg("--lead-investigator"),
            as_of_arg(),
        ),
    ),
    ("show", "show one investigation with evidence and recommendations", (_ID,)),
    (
        "evidence",
        "append an evidence item (append-only log)",
        (
            _ID,
            ("--kind", {"required": True, "choices": list(EVIDENCE_KINDS)}),
            text_arg("--description", required=True),
            text_arg("--collected-by", required=True),
            ("--collected-on", REQUIRED_DATE_KWARGS),
            text_arg("--reference-path"),
        ),
    ),
    (
        "conclude",
        "record findings and root cause (evidence required)",
        (
            _ID,
            ("--root-cause-category", {"required": True, "choices": list(ROOT_CAUSE_CATEGORIES)}),
            text_arg("--root-cause-detail", required=True),
            text_arg("--findings-summary", required=True),
            ("--concluded-on", REQUIRED_DATE_KWARGS),
        ),
    ),
    (
        "recommend",
        "add a recommendation",
        (
            _ID,
            text_arg("--description", required=True),
            text_arg("--owner", required=True),
            ("--due-on", REQUIRED_DATE_KWARGS),
            ("--priority", {"choices": list(RECOMMENDATION_PRIORITIES), "default": "medium"}),
        ),
    ),
    (
        "recommendations",
        "list recommendations with overdue flags",
        (
            ("--status", {"choices": list(RECOMMENDATION_STATUSES)}),
            text_arg("--owner"),
            as_of_arg(),
        ),
    ),
    (
        "action",
        "convert a recommendation to a corrective action",
        (id_arg("recommendation_id"), ("--actioned-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "reject",
        "reject a recommendation with a reason",
        (id_arg("recommendation_id"), reason_arg(), ("--rejected-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "sign-off",
        "segregated sign-off (not lead or concluder)",
        (_ID, ("--signed-off-on", REQUIRED_DATE_KWARGS), text_arg("--signoff-notes")),
    ),
    (
        "cancel",
        "cancel a live investigation with a reason",
        (_ID, reason_arg(), ("--cancelled-on", REQUIRED_DATE_KWARGS)),
    ),
    ("summary", "investigation position and sign-off rate", (as_of_arg(),)),
    ("root-causes", "root-cause category counts and shares", ()),
    ("ageing", "live investigations and undecided recommendations", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("investigation", "open"): bind(open_investigation, required_dates=("opened_on", "due_on")),
    ("investigation", "list"): bind(list_investigations),
    ("investigation", "show"): bind(get_investigation),
    ("investigation", "evidence"): bind(add_evidence, required_dates=("collected_on",)),
    ("investigation", "conclude"): bind(conclude_investigation, required_dates=("concluded_on",)),
    ("investigation", "recommend"): bind(add_recommendation, required_dates=("due_on",)),
    ("investigation", "recommendations"): bind(list_recommendations),
    ("investigation", "action"): bind(convert_recommendation, required_dates=("actioned_on",)),
    ("investigation", "reject"): bind(reject_recommendation, required_dates=("rejected_on",)),
    ("investigation", "sign-off"): bind(sign_off_investigation, required_dates=("signed_off_on",)),
    ("investigation", "cancel"): bind(cancel_investigation, required_dates=("cancelled_on",)),
    ("investigation", "summary"): bind(investigation_summary, today_dates=("as_of",)),
    ("investigation", "root-causes"): bind(root_cause_report),
    ("investigation", "ageing"): bind(investigation_ageing, today_dates=("as_of",)),
    ("report", "investigations"): bind(investigation_summary, today_dates=("as_of",)),
    ("report", "root-causes"): bind(root_cause_report),
    ("report", "investigation-ageing"): bind(investigation_ageing, today_dates=("as_of",)),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("investigations", "investigation position and sign-off rate", (as_of_arg(),)),
    ("root-causes", "root-cause category counts and shares", ()),
    (
        "investigation-ageing",
        "live investigations and undecided recommendations",
        (as_of_arg(),),
    ),
)

register, register_reports, dispatch = cli_module(
    groups=(("investigation", "incident investigations and recommendations", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

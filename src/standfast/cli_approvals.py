"""CLI commands for approval chains and delegations."""

from __future__ import annotations

from standfast.approval_apply import apply_chain
from standfast.approval_delegations import (
    create_delegation,
    list_delegations,
    revoke_delegation,
)
from standfast.approval_reports import (
    approval_ageing,
    approval_summary,
    pending_by_approver,
)
from standfast.approvals import (
    APPROVAL_ROLES,
    CHAIN_STATUSES,
    DECISIONS,
    SUBJECT_KINDS,
    cancel_chain,
    create_chain,
    decide_step,
    expire_chains,
    get_chain,
    list_chains,
)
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

_ID = id_arg("chain_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "open an approval chain over a purchase order, discount or credit limit",
        (
            ("--subject-kind", {"required": True, "choices": list(SUBJECT_KINDS)}),
            int_arg("--subject-id", required=True),
            text_arg("--title", required=True),
            (
                "--step",
                {
                    "action": "append",
                    "required": True,
                    "dest": "steps",
                    "metavar": "role:manager|named:jo",
                    "help": "one approval step, repeatable, decided in order",
                },
            ),
            ("--requested-on", REQUIRED_DATE_KWARGS),
            ("--expires-on", REQUIRED_DATE_KWARGS),
            text_arg("--amount-cents", help_text="decimal amount for credit limit chains"),
            int_arg("--amount-bp"),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list approval chains with expiry flags",
        (
            ("--status", {"choices": list(CHAIN_STATUSES)}),
            ("--subject-kind", {"choices": list(SUBJECT_KINDS)}),
            text_arg("--requested-by"),
            as_of_arg(),
        ),
    ),
    ("show", "show one chain with its steps", (_ID,)),
    (
        "decide",
        "decide the current step (segregated, in order)",
        (
            _ID,
            ("--decision", {"required": True, "choices": list(DECISIONS)}),
            ("--decided-on", REQUIRED_DATE_KWARGS),
            ("--as-role", {"choices": list(APPROVAL_ROLES)}),
            text_arg("--notes"),
        ),
    ),
    (
        "apply",
        "apply an approved chain to its subject exactly once",
        (_ID, ("--applied-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "cancel",
        "withdraw a pending chain (requester only)",
        (_ID, reason_arg(), ("--cancelled-on", REQUIRED_DATE_KWARGS)),
    ),
    ("expire", "sweep pending chains past expiry", (as_of_arg(),)),
    (
        "delegate",
        "delegate named-approver authority for a date window",
        (
            text_arg("--delegator", required=True),
            text_arg("--delegate", required=True),
            ("--starts-on", REQUIRED_DATE_KWARGS),
            ("--ends-on", REQUIRED_DATE_KWARGS),
            reason_arg(),
            ("--subject-kind", {"choices": list(SUBJECT_KINDS)}),
        ),
    ),
    (
        "delegations",
        "list delegations with active flags",
        (text_arg("--delegate"), text_arg("--delegator"), as_of_arg()),
    ),
    (
        "revoke-delegation",
        "revoke a delegation with a reason",
        (id_arg("delegation_id"), reason_arg(), ("--revoked-on", REQUIRED_DATE_KWARGS)),
    ),
    ("summary", "approval position and approval rate", (as_of_arg(),)),
    ("queue", "pending chains grouped by who must act next", (as_of_arg(),)),
    ("ageing", "pending chains bucketed by days to expiry", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("approval", "create"): bind(
        create_chain,
        required_dates=("requested_on", "expires_on"),
    ),
    ("approval", "list"): bind(list_chains),
    ("approval", "show"): bind(get_chain),
    ("approval", "decide"): bind(decide_step, required_dates=("decided_on",)),
    ("approval", "apply"): bind(apply_chain, required_dates=("applied_on",)),
    ("approval", "cancel"): bind(cancel_chain, required_dates=("cancelled_on",)),
    ("approval", "expire"): bind(expire_chains, today_dates=("as_of",)),
    ("approval", "delegate"): bind(create_delegation, required_dates=("starts_on", "ends_on")),
    ("approval", "delegations"): bind(list_delegations),
    ("approval", "revoke-delegation"): bind(revoke_delegation, required_dates=("revoked_on",)),
    ("approval", "summary"): bind(approval_summary, today_dates=("as_of",)),
    ("approval", "queue"): bind(pending_by_approver, today_dates=("as_of",)),
    ("approval", "ageing"): bind(approval_ageing, today_dates=("as_of",)),
    ("report", "approvals"): bind(approval_summary, today_dates=("as_of",)),
    ("report", "approval-queue"): bind(pending_by_approver, today_dates=("as_of",)),
    ("report", "approval-ageing"): bind(approval_ageing, today_dates=("as_of",)),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("approvals", "approval position and approval rate", (as_of_arg(),)),
    ("approval-queue", "pending chains by who must act next", (as_of_arg(),)),
    ("approval-ageing", "pending chains by days to expiry", (as_of_arg(),)),
)

register, register_reports, dispatch = cli_module(
    groups=(("approval", "approval chains and delegations", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

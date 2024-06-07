"""CLI commands for component testing and quarantine."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.components import CATEGORIES
from standfast.testing import (
    REGIME_STATUSES,
    SOURCE_POOLS,
    TEST_KINDS,
    create_regime,
    get_regime,
    get_test,
    list_regimes,
    list_tests,
    record_test,
    retire_regime,
)
from standfast.testing_reports import (
    due_report,
    overdue_report,
    quarantine_report,
    summary_report,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "regime-add",
        "create a test regime for a component or category",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            ("--kind", {"choices": list(TEST_KINDS), "required": True}),
            text_arg("--method", required=True),
            int_arg("--interval-days", required=True),
            ("--sku", {}),
            ("--category", {"choices": list(CATEGORIES)}),
            int_arg("--sample-bp", default=10000),
            ("--notes", {}),
        ),
    ),
    (
        "regime-list",
        "list test regimes",
        (
            ("--status", {"choices": list(REGIME_STATUSES)}),
            ("--category", {"choices": list(CATEGORIES)}),
        ),
    ),
    ("regime-show", "show one test regime", (id_arg("regime_id"),)),
    ("regime-retire", "retire a test regime", (id_arg("regime_id"),)),
    (
        "record",
        "record a batch test (failures move to quarantine)",
        (
            ("--sku", {"required": True}),
            int_arg("--quantity-tested", required=True),
            int_arg("--quantity-failed", required=True),
            text_arg("--tester", required=True),
            ("--tested-on", {"help": "ISO date YYYY-MM-DD (default: today)"}),
            int_arg("--regime-id"),
            ("--kind", {"choices": list(TEST_KINDS)}),
            ("--method", {}),
            ("--source-pool", {"choices": list(SOURCE_POOLS), "default": "serviceable"}),
            ("--notes", {}),
        ),
    ),
    ("show", "show one batch test record", (id_arg("test_id"),)),
    (
        "list",
        "list batch test records",
        (
            ("--sku", {}),
            ("--kind", {"choices": list(TEST_KINDS)}),
            ("--source-pool", {"choices": list(SOURCE_POOLS)}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("testing-due", "component test due states by regime", (as_of_arg(), ("--sku", {}))),
    ("testing-overdue", "never-tested and overdue component tests", (as_of_arg(),)),
    ("quarantine", "components holding quarantined units", ()),
    (
        "testing-summary",
        "test pass/fail totals by category and kind",
        (("--category", {"choices": list(CATEGORIES)}),),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("testing", "regime-add"): bind(create_regime),
    ("testing", "regime-list"): bind(list_regimes),
    ("testing", "regime-show"): bind(get_regime),
    ("testing", "regime-retire"): bind(retire_regime),
    ("testing", "record"): bind(record_test, dates=("tested_on",)),
    ("testing", "show"): bind(get_test),
    ("testing", "list"): bind(list_tests),
    ("report", "testing-due"): bind(due_report, dates=("as_of",)),
    ("report", "testing-overdue"): bind(overdue_report, dates=("as_of",)),
    ("report", "quarantine"): bind(quarantine_report),
    ("report", "testing-summary"): bind(summary_report),
}

register, register_reports, dispatch = cli_module(
    groups=(("testing", "component test regimes, batch tests and quarantine", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)

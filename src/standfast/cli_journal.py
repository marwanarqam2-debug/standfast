"""CLI commands for the accounting journal."""

from __future__ import annotations

import argparse

from standfast.accounts import (
    ACCOUNT_STATUSES,
    ACCOUNT_TYPES,
    NORMAL_BALANCES,
    add_account,
    archive_account,
    get_account,
    install_standard_accounts,
    list_accounts,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    bind,
    id_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.journal import SOURCE_TYPES, add_manual_entry, get_entry, list_entries
from standfast.journal_derive import derive_journal
from standfast.journal_periods import list_periods, lock_period, unlock_period
from standfast.journal_reports import (
    account_ledger,
    export_journal_csv,
    journal_summary,
    trial_balance,
    unposted_report,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    ("accounts-install", "install the standard chart of accounts", ()),
    (
        "accounts-list",
        "list chart of accounts",
        (
            ("--account-type", {"choices": list(ACCOUNT_TYPES)}),
            ("--status", {"choices": list(ACCOUNT_STATUSES)}),
        ),
    ),
    (
        "accounts-add",
        "add a chart account",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            ("--account-type", {"required": True, "choices": list(ACCOUNT_TYPES)}),
            ("--normal-balance", {"required": True, "choices": list(NORMAL_BALANCES)}),
        ),
    ),
    ("accounts-show", "show one chart account", (id_arg("account_id"),)),
    ("accounts-archive", "archive a non-system account", (id_arg("account_id"),)),
    (
        "derive",
        "derive journal entries from operational records (idempotent)",
        (("--through-date", _DATE),),
    ),
    (
        "list",
        "list journal entries",
        (
            ("--source-type", {"choices": list(SOURCE_TYPES)}),
            ("--date-from", _DATE),
            ("--date-to", _DATE),
        ),
    ),
    ("show", "show one journal entry with lines", (id_arg("entry_id"),)),
    (
        "manual",
        "post a manual balanced entry (repeat --line CODE:debit:CENTS)",
        (
            ("--entry-date", {"required": True, **_DATE}),
            text_arg("--memo", required=True),
            (
                "--line",
                {
                    "dest": "lines",
                    "action": "append",
                    "required": True,
                    "help": "CODE:debit:CENTS or CODE:credit:CENTS",
                },
            ),
        ),
    ),
    ("periods", "list journal periods and entry months", ()),
    (
        "period-lock",
        "lock a journal month against posting",
        (text_arg("--period-month", required=True, help_text="YYYY-MM"), reason_arg()),
    ),
    (
        "period-unlock",
        "unlock a journal month (different actor than the locker)",
        (text_arg("--period-month", required=True, help_text="YYYY-MM"), reason_arg()),
    ),
    (
        "export-csv",
        "export journal lines as formula-guarded CSV (0600)",
        (
            text_arg("--path", required=True),
            ("--date-from", _DATE),
            ("--date-to", _DATE),
            ("--overwrite", {"action": "store_true"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("trial-balance", "trial balance by account", (as_of_arg(),)),
    (
        "account-ledger",
        "one account's journal lines with running balance",
        (text_arg("--account-code", required=True), ("--date-from", _DATE), ("--date-to", _DATE)),
    ),
    ("journal-summary", "journal entries by source and month", ()),
    (
        "journal-unposted",
        "derivable journal candidates not yet posted",
        (("--through-date", _DATE),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "journal", "accounting journal and chart of accounts", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("journal", "accounts-install"): bind(install_standard_accounts),
    ("journal", "accounts-list"): bind(list_accounts),
    ("journal", "accounts-add"): bind(add_account),
    ("journal", "accounts-show"): bind(get_account),
    ("journal", "accounts-archive"): bind(archive_account),
    ("journal", "derive"): bind(derive_journal, dates=("through_date",)),
    ("journal", "list"): bind(list_entries, dates=("date_from", "date_to")),
    ("journal", "show"): bind(get_entry),
    ("journal", "manual"): bind(add_manual_entry, required_dates=("entry_date",)),
    ("journal", "periods"): bind(list_periods),
    ("journal", "period-lock"): bind(lock_period),
    ("journal", "period-unlock"): bind(unlock_period),
    ("journal", "export-csv"): bind(export_journal_csv, dates=("date_from", "date_to")),
    ("report", "trial-balance"): bind(trial_balance, dates=("as_of",)),
    ("report", "account-ledger"): bind(account_ledger, dates=("date_from", "date_to")),
    ("report", "journal-summary"): bind(journal_summary),
    ("report", "journal-unposted"): bind(unposted_report, dates=("through_date",)),
}

dispatch = make_dispatch(_HANDLERS)

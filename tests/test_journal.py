"""Journal core: balanced manual posting and refusals."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.accounts import install_standard_accounts
from standfast.errors import ValidationError
from standfast.journal import add_manual_entry, get_entry, list_entries, parse_manual_line
from standfast.store import Database


def test_manual_entry_balances_and_reads_back(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    entry = add_manual_entry(
        db,
        actor="sam",
        entry_date=date(2026, 1, 15),
        memo="Opening balances",
        lines=["1000:debit:50000", "4000:credit:50000"],
    )
    assert entry["reference"].startswith("JRN-")
    assert entry["total_cents"] == 50000
    assert len(entry["lines"]) == 2
    assert get_entry(db, int(entry["id"]))["memo"] == "Opening balances"
    assert len(list_entries(db, source_type="manual")) == 1
    assert list_entries(db, date_from=date(2026, 2, 1)) == []


def test_manual_entry_refuses_unbalanced(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    with pytest.raises(ValidationError) as exc:
        add_manual_entry(
            db,
            actor="sam",
            entry_date=date(2026, 1, 15),
            memo="Wrong",
            lines=["1000:debit:50000", "4000:credit:49999"],
        )
    assert exc.value.code == "journal_unbalanced"
    assert list_entries(db) == []


def test_manual_entry_refuses_unknown_account_and_bad_specs(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    with pytest.raises(ValidationError):
        add_manual_entry(
            db,
            actor="sam",
            entry_date=date(2026, 1, 15),
            memo="Wrong",
            lines=["9999:debit:100", "4000:credit:100"],
        )
    for spec in ("1000:debit", "1000:sideways:100", "1000:debit:0", "1000:debit:1.5"):
        with pytest.raises(ValidationError):
            parse_manual_line(spec)
    assert parse_manual_line("1000:credit:250") == ("1000", "credit", 250)

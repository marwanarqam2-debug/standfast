"""Trial balance, ledger, summary, unposted and journal CSV."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from standfast.accounts import install_standard_accounts
from standfast.catalogue import create_customer
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.journal import add_manual_entry
from standfast.journal_derive import derive_journal
from standfast.journal_reports import (
    account_ledger,
    export_journal_csv,
    journal_summary,
    trial_balance,
    unposted_report,
)
from standfast.payments import record_payment
from standfast.store import Database


def _seed(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    customer = create_customer(db, actor="sam", name="Acme")
    invoice = create_invoice(
        db, actor="sam", customer_id=int(customer["id"]), tax_rate_basis_points=2000
    )
    add_invoice_line(
        db,
        actor="sam",
        invoice_id=int(invoice["id"]),
        kind="manual",
        description="=SUM(A1:A2) hire",
        quantity=1,
        unit_price_cents=10_000,
    )
    issue_invoice(db, actor="sam", invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 10))
    record_payment(
        db,
        actor="sam",
        invoice_id=int(invoice["id"]),
        amount_cents=12_000,
        paid_on=date(2026, 1, 20),
    )


def test_trial_balance_balances(db: Database) -> None:
    _seed(db)
    assert unposted_report(db)["pending"] == {"invoice": 1, "payment": 1}
    derive_journal(db, actor="sam")
    assert unposted_report(db)["pending_total"] == 0
    balance = trial_balance(db)
    assert balance["balanced"] is True
    assert balance["total_debit_cents"] == balance["total_credit_cents"] == 24_000
    by_code = {row["code"]: row for row in balance["accounts"]}
    assert by_code["1000"]["balance_cents"] == 12_000  # cash
    assert by_code["1100"]["balance_cents"] == 0  # receivable settled
    assert by_code["4000"]["balance_cents"] == 10_000  # revenue
    assert by_code["2100"]["balance_cents"] == 2_000  # tax payable
    early = trial_balance(db, as_of=date(2026, 1, 15))
    assert early["total_debit_cents"] == 12_000


def test_account_ledger_running_balance(db: Database) -> None:
    _seed(db)
    derive_journal(db, actor="sam")
    ledger = account_ledger(db, account_code="1100")
    assert [line["balance_cents"] for line in ledger["lines"]] == [12_000, 0]
    assert ledger["closing_balance_cents"] == 0
    february = account_ledger(db, account_code="1100", date_from=date(2026, 2, 1))
    assert february["opening_balance_cents"] == 0
    assert february["lines"] == []


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_summary_and_csv_export(db: Database, tmp_path: Path) -> None:
    _seed(db)
    derive_journal(db, actor="sam")
    add_manual_entry(
        db,
        actor="sam",
        entry_date=date(2026, 2, 1),
        memo="=cmd|calc",
        lines=["1000:debit:100", "4000:credit:100"],
    )
    summary = journal_summary(db)
    assert {row["source_type"]: row["entries"] for row in summary["by_source"]} == {
        "invoice": 1,
        "manual": 1,
        "payment": 1,
    }
    out = tmp_path / "journal.csv"
    result = export_journal_csv(db, actor="sam", path=out)
    assert result["line_count"] == 7
    text = out.read_text()
    assert "'=cmd|calc" in text  # formula guard
    assert oct(out.stat().st_mode)[-3:] == "600"

"""Payslip document: exact amounts, configured-deduction labelling."""

from __future__ import annotations

import json
from datetime import date

from standfast.deductions import add_deduction_rule
from standfast.documents.core import render_document
from standfast.documents.payslip import payslip_document
from standfast.payroll import create_pay_run
from standfast.payroll_lifecycle import approve_pay_run, pay_pay_run
from standfast.store import Database
from test_payroll import MONDAY, approved_sheet


def test_payslip_text_and_totals(db: Database) -> None:
    approved_sheet(db)
    add_deduction_rule(db, actor="sam", code="PENSION", name="Pension", kind="bp", rate_bp=500)
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    line_id = int(run["lines"][0]["id"])
    document = payslip_document(db, line_id, issued_on=date(2026, 1, 15))
    assert document["kind"] == "payslip"
    totals = {t["label"]: t["amount_cents"] for t in document["totals"]}
    assert totals == {"Gross pay": 19_200, "Total deductions": 960, "Net pay": 18_240}
    text = render_document(document, format="text")
    assert "yard-configured" in text
    assert "no tax tables" in text
    approve_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    pay_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    paid_text = render_document(
        payslip_document(db, line_id, issued_on=date(2026, 1, 15)), format="text"
    )
    assert "Year to date (2026, paid runs)" in paid_text


def test_payslip_cli(cli, db: Database) -> None:
    # Seed through services on the CLI's database file is awkward;
    # drive the whole flow through the CLI instead in test_cli_payroll.
    assert cli("init")[0] == 0
    code, out, _ = cli("document", "payslip", "999", as_json=True)
    assert code == 1
    assert json.loads(out) if out.strip() else True

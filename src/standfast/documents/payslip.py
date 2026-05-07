"""Payslip document: one member's line from one pay run.

Assembled from the snapshotted pay-run line, so it shows exactly
what was (or will be) paid: gross from approved timesheets, each
configured deduction with its basis, and exact net. Deductions are
labelled as yard-configured -- the payslip makes no claim that a
rule matches any jurisdiction's tax law. Year-to-date paid totals
for the pay date's year are included when the run is paid.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.errors import NotFoundError
from standfast.money import format_money
from standfast.payroll_reports import ytd_report
from standfast.store import Database, Row, fetch_all, fetch_one


def _basis(deduction: Row) -> str:
    if deduction["kind"] == "bp":
        basis = f"{int(deduction['rate_bp']) / 100:.2f}% of gross (configured)"
    else:
        basis = f"flat {format_money(int(deduction['flat_cents']))} (configured)"
    if deduction["cap_cents"] is not None:
        basis += f", capped at {format_money(int(deduction['cap_cents']))}"
    return basis


def payslip_document(db: Database, pay_run_line_id: int, *, issued_on: date | None = None) -> Row:
    with db.read() as conn:
        line = fetch_one(
            conn,
            "SELECT l.*, m.name AS member_name, r.reference AS run_reference,"
            " r.period_start, r.period_end, r.pay_date, r.status AS run_status,"
            " r.payment_method, r.payment_reference"
            " FROM pay_run_lines l"
            " JOIN crew_members m ON m.id = l.member_id"
            " JOIN pay_runs r ON r.id = l.pay_run_id"
            " WHERE l.id = ?",
            (pay_run_line_id,),
        )
        if line is None:
            raise NotFoundError(
                f"pay run line {pay_run_line_id} does not exist",
                code="pay_run_line_not_found",
            )
        deductions = fetch_all(
            conn,
            "SELECT * FROM pay_run_line_deductions WHERE pay_run_line_id = ? ORDER BY code, id",
            (pay_run_line_id,),
        )
        weeks = fetch_all(
            conn,
            "SELECT t.week_start FROM pay_run_timesheets prt"
            " JOIN timesheets t ON t.id = prt.timesheet_id"
            " WHERE prt.pay_run_id = ? AND t.member_id = ?"
            " ORDER BY t.week_start",
            (line["pay_run_id"], line["member_id"]),
        )
    sections: list[Row] = [
        table_section(
            "Earnings",
            ["Item", "Minutes", "Amount"],
            [
                [
                    "Gross pay (approved timesheets)",
                    str(line["minutes"]),
                    format_money(int(line["gross_cents"])),
                ]
            ],
        ),
        table_section(
            "Deductions (yard-configured)",
            ["Code", "Name", "Basis", "Amount"],
            [
                [
                    str(d["code"]),
                    str(d["name"]),
                    _basis(d),
                    format_money(int(d["amount_cents"])),
                ]
                for d in deductions
            ]
            or [["-", "No configured deductions", "-", format_money(0)]],
        ),
        lines_section(
            "Timesheets",
            [f"Week starting {week['week_start']}" for week in weeks]
            or ["Timesheet links were freed when the run was cancelled."],
        ),
    ]
    if line["run_status"] == "paid":
        year = int(str(line["pay_date"])[:4])
        ytd = next(
            (row for row in ytd_report(db, year=year) if row["member_id"] == line["member_id"]),
            None,
        )
        if ytd is not None:
            sections.append(
                lines_section(
                    f"Year to date ({year}, paid runs)",
                    [
                        f"Gross {format_money(int(ytd['gross_cents']))},"
                        f" deductions {format_money(int(ytd['deductions_cents']))},"
                        f" net {format_money(int(ytd['net_cents']))}"
                        f" across {ytd['pay_runs']} pay run(s)."
                    ],
                )
            )
    return new_document(
        db,
        kind="payslip",
        title="Payslip",
        reference=f"{line['run_reference']}-{line['member_id']}",
        party_name=str(line["member_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Pay run", line["run_reference"]),
            ("Period", f"{line['period_start']} to {line['period_end']}"),
            ("Pay date", line["pay_date"]),
            ("Run status", line["run_status"]),
            (
                "Payment",
                (line["payment_method"] or "not paid yet")
                + (f" ({line['payment_reference']})" if line["payment_reference"] else ""),
            ),
        ),
        sections=sections,
        totals=[
            ("Gross pay", int(line["gross_cents"])),
            ("Total deductions", int(line["deductions_cents"])),
            ("Net pay", int(line["net_cents"])),
        ],
        notes=notes_with(
            "Deductions are yard-configured rules, snapshotted on the pay run. "
            "Standfast holds no tax tables and makes no claim that a configured "
            "rule matches any jurisdiction's law."
        ),
    )

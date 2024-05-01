"""Pay runs: approved timesheets become exact net pay.

Creation gathers approved, not-yet-in-a-run timesheets whose week
starts inside the period, groups them per member, and snapshots
the active deduction rules onto each line. Gross is the sum of the
timesheet entries' snapshotted costs -- payroll never reprices
labour. If configured deductions would exceed a member's gross
the whole run is refused naming the member; net pay is never
clamped at zero to make the arithmetic look fine.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.deductions import deduction_amount
from standfast.errors import ConflictError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import optional_text, require_actor, require_choice, require_date_range

PAY_RUN_STATUSES = ("draft", "approved", "paid", "cancelled")
PAYMENT_METHODS = ("bank_transfer", "cash", "cheque", "other")


def pay_run_row(conn: sqlite3.Connection, pay_run_id: int) -> Row:
    row = require_row(
        conn,
        "SELECT * FROM pay_runs WHERE id = ?",
        (pay_run_id,),
        f"pay run {pay_run_id} does not exist",
        code="pay_run_not_found",
    )
    lines = fetch_all(
        conn,
        "SELECT l.*, m.name AS member_name FROM pay_run_lines l"
        " JOIN crew_members m ON m.id = l.member_id"
        " WHERE l.pay_run_id = ? ORDER BY m.name, l.id",
        (pay_run_id,),
    )
    for line in lines:
        line["deductions"] = fetch_all(
            conn,
            "SELECT * FROM pay_run_line_deductions WHERE pay_run_line_id = ? ORDER BY code, id",
            (line["id"],),
        )
        line["timesheet_ids"] = [
            int(link["timesheet_id"])
            for link in fetch_all(
                conn,
                "SELECT prt.timesheet_id FROM pay_run_timesheets prt"
                " JOIN timesheets t ON t.id = prt.timesheet_id"
                " WHERE prt.pay_run_id = ? AND t.member_id = ?"
                " ORDER BY t.week_start, t.id",
                (pay_run_id, line["member_id"]),
            )
        ]
    row["lines"] = lines
    return row


def get_pay_run(db: Database, pay_run_id: int) -> Row:
    with db.read() as conn:
        return pay_run_row(conn, pay_run_id)


def list_pay_runs(db: Database, *, status: str | None = None) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(require_choice(status, PAY_RUN_STATUSES, field="pay run status"))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            f"SELECT * FROM pay_runs{where} ORDER BY pay_date, id",  # noqa: S608
            tuple(params),
        )


def create_pay_run(
    db: Database,
    *,
    actor: str,
    period_start: date,
    period_end: date,
    pay_date: date,
    notes: str | None = None,
) -> Row:
    """Create a draft pay run from approved timesheets in the period."""
    actor = require_actor(actor)
    require_date_range(period_start, period_end, start_field="period start", end_field="period end")
    with db.transaction() as conn:
        sheets = fetch_all(
            conn,
            "SELECT t.id, t.member_id, m.name AS member_name,"
            " COALESCE(SUM(e.minutes), 0) AS minutes,"
            " COALESCE(SUM(e.cost_cents), 0) AS gross_cents"
            " FROM timesheets t"
            " JOIN crew_members m ON m.id = t.member_id"
            " LEFT JOIN timesheet_entries e ON e.timesheet_id = t.id"
            " WHERE t.status = 'approved' AND t.week_start BETWEEN ? AND ?"
            " AND NOT EXISTS (SELECT 1 FROM pay_run_timesheets prt"
            "                 WHERE prt.timesheet_id = t.id)"
            " GROUP BY t.id ORDER BY m.name, t.week_start, t.id",
            (period_start.isoformat(), period_end.isoformat()),
        )
        if not sheets:
            raise ConflictError(
                "no approved timesheets in the period that are not already in a pay run",
                code="pay_run_no_timesheets",
            )
        rules = fetch_all(
            conn,
            "SELECT * FROM deduction_rules WHERE status = 'active' ORDER BY code, id",
        )
        by_member: dict[int, Row] = {}
        for sheet in sheets:
            member = by_member.setdefault(
                int(sheet["member_id"]),
                {
                    "member_id": int(sheet["member_id"]),
                    "member_name": sheet["member_name"],
                    "minutes": 0,
                    "gross_cents": 0,
                    "timesheet_ids": [],
                },
            )
            member["minutes"] += int(sheet["minutes"])
            member["gross_cents"] += int(sheet["gross_cents"])
            member["timesheet_ids"].append(int(sheet["id"]))
        prepared: list[Row] = []
        for member in by_member.values():
            deductions = [
                (rule, deduction_amount(rule, int(member["gross_cents"]))) for rule in rules
            ]
            total_deductions = sum(amount for _rule, amount in deductions)
            if total_deductions > int(member["gross_cents"]):
                raise ConflictError(
                    f"configured deductions ({total_deductions} cents) exceed"
                    f" gross pay ({member['gross_cents']} cents) for"
                    f" {member['member_name']}; fix the rules or the timesheets",
                    code="pay_run_deductions_exceed_gross",
                )
            prepared.append(
                {
                    **member,
                    "deductions": deductions,
                    "deductions_cents": total_deductions,
                    "net_cents": int(member["gross_cents"]) - total_deductions,
                }
            )
        gross = sum(int(line["gross_cents"]) for line in prepared)
        deductions_total = sum(int(line["deductions_cents"]) for line in prepared)
        cursor = conn.execute(
            "INSERT INTO pay_runs (reference, period_start, period_end, pay_date,"
            " gross_cents, deductions_cents, net_cents, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                period_start.isoformat(),
                period_end.isoformat(),
                pay_date.isoformat(),
                gross,
                deductions_total,
                gross - deductions_total,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        pay_run_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "pay_runs", pay_run_id, "PAY")
        for line in prepared:
            line_cursor = conn.execute(
                "INSERT INTO pay_run_lines (pay_run_id, member_id, minutes,"
                " gross_cents, deductions_cents, net_cents)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    pay_run_id,
                    line["member_id"],
                    line["minutes"],
                    line["gross_cents"],
                    line["deductions_cents"],
                    line["net_cents"],
                ),
            )
            line_id = int(line_cursor.lastrowid or 0)
            for rule, amount in line["deductions"]:
                conn.execute(
                    "INSERT INTO pay_run_line_deductions (pay_run_line_id,"
                    " deduction_rule_id, code, name, kind, rate_bp, flat_cents,"
                    " cap_cents, amount_cents) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        line_id,
                        rule["id"],
                        rule["code"],
                        rule["name"],
                        rule["kind"],
                        rule["rate_bp"],
                        rule["flat_cents"],
                        rule["cap_cents"],
                        amount,
                    ),
                )
            for timesheet_id in line["timesheet_ids"]:
                conn.execute(
                    "INSERT INTO pay_run_timesheets (pay_run_id, timesheet_id) VALUES (?, ?)",
                    (pay_run_id, timesheet_id),
                )
        db.audit(
            conn,
            actor=actor,
            action="payroll.pay_run_create",
            entity_type="pay_run",
            entity_id=pay_run_id,
            detail={
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "pay_date": pay_date.isoformat(),
                "members": len(prepared),
                "timesheets": len(sheets),
                "gross_cents": gross,
                "net_cents": gross - deductions_total,
            },
        )
        return pay_run_row(conn, pay_run_id)

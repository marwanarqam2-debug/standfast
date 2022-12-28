"""Labour costing reports, design variance and the payroll export.

Only ``approved`` and ``paid`` timesheets count as cost: draft and
submitted sheets are claims, not yet agreed labour. That rule is the
same in every report here and in the payroll export, so the numbers
always reconcile with each other.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from pathlib import Path

from standfast.data_export import guard_formula_cell
from standfast.errors import ValidationError
from standfast.files import write_private_file
from standfast.store import Database, Row, fetch_all
from standfast.timesheets import ENTRY_KINDS, monday_of
from standfast.validate import require_actor, require_choice

COSTED_STATUSES = ("approved", "paid")

# Closed allowlist of grouping fragments; user input selects a key,
# never supplies SQL.
_GROUPINGS: dict[str, tuple[str, str]] = {
    "job": ("COALESCE(j.reference, '(unassigned)')", "j.reference"),
    "hire": ("COALESCE(h.reference, '(unassigned)')", "h.reference"),
    "customer": ("COALESCE(cu.name, '(unassigned)')", "cu.name"),
    "week": ("t.week_start", "t.week_start"),
    "member": ("m.name", "m.name"),
}
GROUP_BY_CHOICES = tuple(_GROUPINGS)


def labour_cost_report(
    db: Database,
    *,
    group_by: str = "week",
    date_from: date | None = None,
    date_to: date | None = None,
) -> Row:
    """Approved/paid labour minutes and cost, grouped one way.

    Job/hire/customer groupings put entries with no job (yard work,
    travel, leave) in an explicit ``(unassigned)`` bucket rather than
    dropping them, so group totals always sum to the report total.
    """
    clean_group = require_choice(group_by, GROUP_BY_CHOICES, field="group by")
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    label_sql, group_sql = _GROUPINGS[clean_group]
    with db.read() as conn:
        rows = fetch_all(
            conn,
            f"SELECT {label_sql} AS label, SUM(e.minutes) AS minutes,"  # noqa: S608
            " SUM(e.cost_cents) AS cost_cents, COUNT(*) AS entries"
            " FROM timesheet_entries e"
            " JOIN timesheets t ON t.id = e.timesheet_id"
            " JOIN crew_members m ON m.id = t.member_id"
            " LEFT JOIN jobs j ON j.id = e.job_id"
            " LEFT JOIN hires h ON h.id = j.hire_id"
            " LEFT JOIN customers cu ON cu.id = COALESCE(j.customer_id, h.customer_id)"
            " WHERE t.status IN ('approved', 'paid')"
            " AND (? IS NULL OR e.entry_date >= ?)"
            " AND (? IS NULL OR e.entry_date <= ?)"
            f" GROUP BY {group_sql} ORDER BY cost_cents DESC, label",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
    for row in rows:
        row["minutes"] = int(row["minutes"])
        row["cost_cents"] = int(row["cost_cents"])
        row["entries"] = int(row["entries"])
    return {
        "group_by": clean_group,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "rows": rows,
        "total_minutes": sum(row["minutes"] for row in rows),
        "total_cost_cents": sum(row["cost_cents"] for row in rows),
    }


def design_variance_report(db: Database, *, hire_id: int | None = None) -> list[Row]:
    """Actual crew minutes vs the design take-off estimate, per job.

    The estimate comes from the quote that converted into the hire
    (``erection_crew_hours`` / ``dismantle_crew_hours`` in its stored
    design). Jobs whose hire has no design estimate are reported with
    ``estimate_minutes`` null rather than silently omitted; variance
    is actual minus estimate, in minutes and basis points of estimate.
    """
    with db.read() as conn:
        jobs = fetch_all(
            conn,
            "SELECT j.id AS job_id, j.reference AS job_reference, j.kind,"
            " j.scheduled_date, h.id AS hire_id, h.reference AS hire_reference,"
            " q.design_json,"
            " COALESCE((SELECT SUM(e.minutes) FROM timesheet_entries e"
            "   JOIN timesheets t ON t.id = e.timesheet_id"
            "   WHERE e.job_id = j.id AND t.status IN ('approved', 'paid')), 0)"
            "  AS actual_minutes,"
            " COALESCE((SELECT SUM(e.cost_cents) FROM timesheet_entries e"
            "   JOIN timesheets t ON t.id = e.timesheet_id"
            "   WHERE e.job_id = j.id AND t.status IN ('approved', 'paid')), 0)"
            "  AS actual_cost_cents"
            " FROM jobs j JOIN hires h ON h.id = j.hire_id"
            " LEFT JOIN quotes q ON q.converted_hire_id = h.id"
            " WHERE j.kind IN ('erect', 'dismantle')"
            " AND j.status != 'cancelled'"
            " AND (? IS NULL OR h.id = ?)"
            " ORDER BY j.scheduled_date, j.id",
            (hire_id, hire_id),
        )
    rows: list[Row] = []
    for job in jobs:
        estimate_minutes: int | None = None
        if job["design_json"]:
            design = json.loads(str(job["design_json"]))
            key = "erection_crew_hours" if job["kind"] == "erect" else "dismantle_crew_hours"
            hours = design.get(key)
            if isinstance(hours, (int, float)):
                estimate_minutes = round(float(hours) * 60)
        actual = int(job["actual_minutes"])
        variance = actual - estimate_minutes if estimate_minutes is not None else None
        rows.append(
            {
                "job_id": job["job_id"],
                "job_reference": job["job_reference"],
                "kind": job["kind"],
                "scheduled_date": job["scheduled_date"],
                "hire_id": job["hire_id"],
                "hire_reference": job["hire_reference"],
                "estimate_minutes": estimate_minutes,
                "actual_minutes": actual,
                "actual_cost_cents": int(job["actual_cost_cents"]),
                "variance_minutes": variance,
                "variance_bp": (
                    round(variance * 10_000 / estimate_minutes)
                    if variance is not None and estimate_minutes
                    else None
                ),
            }
        )
    return rows


PAYROLL_COLUMNS = (
    "member_id",
    "member_name",
    "crew_name",
    "week_start",
    *tuple(f"{kind}_minutes" for kind in ENTRY_KINDS),
    "total_minutes",
    "total_cost_cents",
)


def payroll_export(
    db: Database,
    *,
    actor: str,
    week_start: date,
    out_path: str | Path | None = None,
    overwrite: bool = False,
) -> Row:
    """Approved timesheets for one week as payroll CSV.

    Paid sheets are excluded (payroll already ran for them); marking
    paid is the separate step after the file is handed over. Text
    cells are formula-guarded like every other CSV Standfast writes.
    """
    actor = require_actor(actor)
    if week_start != monday_of(week_start):
        raise ValidationError(
            f"week start {week_start.isoformat()} is not a Monday;"
            f" the week containing it starts {monday_of(week_start).isoformat()}",
            code="timesheet_week_not_monday",
        )
    with db.transaction() as conn:
        sheets = fetch_all(
            conn,
            "SELECT t.id AS timesheet_id, t.member_id, m.name AS member_name,"
            " c.name AS crew_name, t.week_start FROM timesheets t"
            " JOIN crew_members m ON m.id = t.member_id"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE t.week_start = ? AND t.status = 'approved'"
            " ORDER BY m.name, t.id",
            (week_start.isoformat(),),
        )
        entries = fetch_all(
            conn,
            "SELECT e.timesheet_id, e.kind, SUM(e.minutes) AS minutes,"
            " SUM(e.cost_cents) AS cost_cents FROM timesheet_entries e"
            " JOIN timesheets t ON t.id = e.timesheet_id"
            " WHERE t.week_start = ? AND t.status = 'approved'"
            " GROUP BY e.timesheet_id, e.kind",
            (week_start.isoformat(),),
        )
        by_sheet: dict[int, dict[str, Row]] = {}
        for entry in entries:
            by_sheet.setdefault(int(entry["timesheet_id"]), {})[str(entry["kind"])] = entry
        rows: list[Row] = []
        for sheet in sheets:
            kinds = by_sheet.get(int(sheet["timesheet_id"]), {})
            row: Row = {
                "member_id": sheet["member_id"],
                "member_name": sheet["member_name"],
                "crew_name": sheet["crew_name"],
                "week_start": sheet["week_start"],
            }
            total_minutes = 0
            total_cost = 0
            for kind in ENTRY_KINDS:
                minutes = int(kinds[kind]["minutes"]) if kind in kinds else 0
                row[f"{kind}_minutes"] = minutes
                total_minutes += minutes
                total_cost += int(kinds[kind]["cost_cents"]) if kind in kinds else 0
            row["total_minutes"] = total_minutes
            row["total_cost_cents"] = total_cost
            rows.append(row)
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(PAYROLL_COLUMNS)
        for row in rows:
            writer.writerow([guard_formula_cell(row[column]) for column in PAYROLL_COLUMNS])
        content = buffer.getvalue()
        db.audit(
            conn,
            actor=actor,
            action="timesheet.payroll_export",
            entity_type="timesheet",
            entity_id=None,
            detail={
                "week_start": week_start.isoformat(),
                "sheets": len(rows),
                "total_cost_cents": sum(int(row["total_cost_cents"]) for row in rows),
            },
        )
    result: Row = {
        "week_start": week_start.isoformat(),
        "rows": rows,
        "row_count": len(rows),
        "total_cost_cents": sum(int(row["total_cost_cents"]) for row in rows),
        "content": content,
    }
    if out_path is not None:
        written = write_private_file(
            out_path, content, overwrite=overwrite, prefix=".standfast-payroll-"
        )
        result["file"] = written
        result.pop("content")
    return result


def hire_labour_margin_report(db: Database) -> list[Row]:
    """Per hire: invoiced revenue vs approved labour cost.

    Revenue is issued invoices' subtotal (ex-tax, deposit excluded --
    tax and deposits are not earnings). Labour is approved/paid
    entries on jobs linked to the hire. Margin basis points are
    null when nothing has been invoiced yet.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT h.id AS hire_id, h.reference, h.status,"
            " cu.name AS customer_name,"
            " COALESCE((SELECT SUM(i.subtotal_cents) FROM invoices i"
            "   WHERE i.hire_id = h.id AND i.status = 'issued'), 0)"
            "   AS revenue_cents,"
            " COALESCE((SELECT SUM(e.cost_cents) FROM timesheet_entries e"
            "   JOIN timesheets t ON t.id = e.timesheet_id"
            "   JOIN jobs j ON j.id = e.job_id"
            "   WHERE j.hire_id = h.id"
            "   AND t.status IN ('approved', 'paid')), 0) AS labour_cents,"
            " COALESCE((SELECT SUM(e.minutes) FROM timesheet_entries e"
            "   JOIN timesheets t ON t.id = e.timesheet_id"
            "   JOIN jobs j ON j.id = e.job_id"
            "   WHERE j.hire_id = h.id"
            "   AND t.status IN ('approved', 'paid')), 0) AS labour_minutes"
            " FROM hires h JOIN customers cu ON cu.id = h.customer_id"
            " ORDER BY h.reference",
        )
    result: list[Row] = []
    for row in rows:
        revenue = int(row["revenue_cents"])
        labour = int(row["labour_cents"])
        if revenue == 0 and labour == 0:
            continue
        result.append(
            {
                **row,
                "revenue_cents": revenue,
                "labour_cents": labour,
                "labour_minutes": int(row["labour_minutes"]),
                "margin_cents": revenue - labour,
                "labour_share_basis_points": (
                    (labour * 10000 + revenue // 2) // revenue if revenue else None
                ),
            }
        )
    return result

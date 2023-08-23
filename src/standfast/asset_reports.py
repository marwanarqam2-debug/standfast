"""Fixed asset reporting: book value, register export, depreciation outlook."""

from __future__ import annotations

import csv
import io
from datetime import date

from standfast.data_export import guard_formula_cell
from standfast.dates import add_month_starts, month_label, parse_period
from standfast.depreciation import schedule
from standfast.errors import ValidationError
from standfast.files import write_private_file
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_positive_int


def book_value_report(db: Database, *, as_of: date) -> Row:
    """Net book value by kind as of a date (entries to that month)."""
    label = month_label(as_of)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT a.kind, COUNT(*) AS asset_count, SUM(a.cost_cents) AS cost_cents,"
            " COALESCE(SUM((SELECT SUM(e.amount_cents) FROM depreciation_entries e"
            "   WHERE e.asset_id = a.id AND e.period_month <= ?)), 0) AS accumulated_cents"
            " FROM assets a WHERE a.acquired_on <= ?"
            " AND (a.status = 'in_service' OR a.disposed_on > ?)"
            " GROUP BY a.kind ORDER BY a.kind",
            (label, as_of.isoformat(), as_of.isoformat()),
        )
    kinds = []
    for row in rows:
        cost, accumulated = int(row["cost_cents"]), int(row["accumulated_cents"])
        kinds.append(
            {
                "kind": row["kind"],
                "asset_count": int(row["asset_count"]),
                "cost_cents": cost,
                "accumulated_cents": accumulated,
                "book_value_cents": cost - accumulated,
            }
        )
    return {
        "as_of": as_of.isoformat(),
        "kinds": kinds,
        "total_cost_cents": sum(int(row["cost_cents"]) for row in kinds),
        "total_accumulated_cents": sum(int(row["accumulated_cents"]) for row in kinds),
        "total_book_value_cents": sum(int(row["book_value_cents"]) for row in kinds),
    }


def export_register_csv(
    db: Database,
    *,
    actor: str,
    path: str,
    as_of: date,
    overwrite: bool = False,
) -> Row:
    """Write the asset register as formula-guarded CSV, atomically.

    Book values are as of ``as_of`` (entries to that month), so the
    register an accountant receives reconciles with the book-value
    report for the same date.
    """
    actor = require_actor(actor)
    label = month_label(as_of)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT a.*, COALESCE((SELECT SUM(e.amount_cents) FROM depreciation_entries e"
            "   WHERE e.asset_id = a.id AND e.period_month <= ?), 0) AS accumulated_cents"
            " FROM assets a ORDER BY a.id",
            (label,),
        )
    columns = [
        "reference",
        "kind",
        "name",
        "quantity",
        "acquired_on",
        "cost_cents",
        "residual_cents",
        "life_months",
        "method",
        "status",
        "accumulated_cents",
        "book_value_cents",
        "disposed_on",
        "disposal_proceeds_cents",
        "disposal_gain_loss_cents",
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        accumulated = int(row["accumulated_cents"])
        values = {
            **row,
            "accumulated_cents": accumulated,
            "book_value_cents": int(row["cost_cents"]) - accumulated,
        }
        writer.writerow([guard_formula_cell(values[column]) for column in columns])
    written = write_private_file(path, buffer.getvalue(), overwrite=overwrite)
    with db.transaction() as conn:
        db.audit(
            conn,
            actor=actor,
            action="asset.register_export",
            entity_type="asset",
            entity_id=None,
            detail={"path": str(path), "as_of": as_of.isoformat(), "assets": len(rows)},
        )
    return {**written, "as_of": as_of.isoformat(), "asset_count": len(rows)}


def depreciation_by_month(db: Database, *, year: int) -> list[Row]:
    """Posted depreciation per month of a calendar year, zeros filled."""
    if not 2000 <= year <= 2100:
        raise ValidationError(f"year must be 2000-2100: {year}", code="year_invalid")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT period_month, SUM(amount_cents) AS total_cents, COUNT(*) AS entries"
            " FROM depreciation_entries WHERE period_month >= ? AND period_month <= ?"
            " GROUP BY period_month",
            (f"{year:04d}-01", f"{year:04d}-12"),
        )
    by_month = {str(row["period_month"]): row for row in rows}
    return [
        {
            "period_month": f"{year:04d}-{month:02d}",
            "total_cents": int(by_month[f"{year:04d}-{month:02d}"]["total_cents"])
            if f"{year:04d}-{month:02d}" in by_month
            else 0,
            "entries": int(by_month[f"{year:04d}-{month:02d}"]["entries"])
            if f"{year:04d}-{month:02d}" in by_month
            else 0,
        }
        for month in range(1, 13)
    ]


def depreciation_forecast(db: Database, *, from_period: str, months: int = 12) -> list[Row]:
    """Scheduled (not yet posted) depreciation for coming months."""
    require_positive_int(months, field="months")
    if months > 60:
        raise ValidationError("depreciation forecast is at most 60 months", code="forecast_wide")
    start = parse_period(from_period)
    labels = [month_label(add_month_starts(start, offset - 1)) for offset in range(1, months + 1)]
    totals = dict.fromkeys(labels, 0)
    with db.read() as conn:
        assets = fetch_all(conn, "SELECT * FROM assets WHERE status = 'in_service' ORDER BY id")
        posted = {
            (int(row["asset_id"]), str(row["period_month"]))
            for row in fetch_all(conn, "SELECT asset_id, period_month FROM depreciation_entries")
        }
    for asset in assets:
        plan = schedule(
            acquired_on=date.fromisoformat(str(asset["acquired_on"])),
            cost_cents=int(asset["cost_cents"]),
            residual_cents=int(asset["residual_cents"]),
            life_months=int(asset["life_months"]),
            method=str(asset["method"]),
            reducing_balance_bp=(
                int(asset["reducing_balance_bp"])
                if asset["reducing_balance_bp"] is not None
                else None
            ),
        )
        for row in plan:
            label = str(row["period_month"])
            if label in totals and (int(asset["id"]), label) not in posted:
                totals[label] += int(row["amount_cents"])
    return [{"period_month": label, "scheduled_cents": totals[label]} for label in labels]


def disposal_report(db: Database, *, year: int) -> Row:
    """Disposals in a calendar year with proceeds and gain/loss."""
    require_positive_int(year, field="year")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT reference, name, kind, disposed_on,"
            " disposal_proceeds_cents AS proceeds_cents,"
            " disposal_gain_loss_cents AS gain_loss_cents, disposal_reason"
            " FROM assets WHERE status = 'disposed'"
            " AND substr(disposed_on, 1, 4) = ? ORDER BY disposed_on, id",
            (f"{year:04d}",),
        )
    return {
        "year": year,
        "disposals": rows,
        "count": len(rows),
        "proceeds_cents": sum(int(row["proceeds_cents"]) for row in rows),
        "gain_loss_cents": sum(int(row["gain_loss_cents"]) for row in rows),
    }

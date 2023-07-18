"""Commercial documents: tender bid summary and budget variance.

Both are internal decision documents assembled from the same records
the reports show -- the bid summary is what goes in the tender file
(checklist, assessment, weighted value), the variance document is
what goes to a management meeting. Record only; never sent.
"""

from __future__ import annotations

from datetime import date

from standfast.budget_reports import forecast_report, variance_report
from standfast.documents.builders import _party
from standfast.documents.core import new_document
from standfast.money import format_money
from standfast.store import Database, Row
from standfast.tenders import get_tender


def _bp_text(bp: int | None) -> str:
    return "not measured" if bp is None else f"{bp / 100:.2f}%"


def tender_bid_document(db: Database, tender_id: int, *, issued_on: date | None = None) -> Row:
    tender = get_tender(db, tender_id)
    name, lines = _party(db, int(tender["customer_id"]))
    assessment = tender["assessment"]
    sections: list[Row] = [
        {
            "heading": "Bid/no-bid checklist",
            "table": {
                "headers": ["Criterion", "Weight", "Score", "Notes"],
                "rows": [
                    [
                        str(item["criterion"]),
                        str(item["weight"]),
                        "unscored" if item["score"] is None else str(item["score"]),
                        str(item["notes"] or ""),
                    ]
                    for item in tender["checklist"]
                ],
            },
        },
        {
            "heading": "Assessment",
            "lines": [
                f"Weighted score: {_bp_text(assessment['score_bp'])} "
                f"({assessment['scored_count']} of {assessment['item_count']} criteria scored).",
                "Recommendation: "
                + (
                    str(assessment["recommendation"])
                    if assessment["recommendation"]
                    else "none -- checklist incomplete"
                )
                + f" (bid at {_bp_text(assessment['bid_threshold_bp'])}, "
                f"marginal at {_bp_text(assessment['marginal_threshold_bp'])}).",
            ],
        },
    ]
    return new_document(
        db,
        kind="tender_bid",
        title="Tender Bid Summary",
        reference=str(tender["reference"]),
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=[
            ("Tender", f"{tender['reference']} -- {tender['title']}"),
            ("Status", str(tender["status"])),
            ("Deadline", str(tender["deadline_date"])),
            ("Win probability", _bp_text(int(tender["win_probability_bp"]))),
        ],
        sections=sections,
        totals=[
            ("Estimated value", int(tender["estimated_value_cents"])),
            ("Probability-weighted value", int(tender["weighted_value_cents"])),
        ],
        notes=[
            "Internal bid record generated from live records. "
            "The weighted value is an expectation, not revenue."
        ],
    )


def budget_variance_document(db: Database, budget_id: int, *, issued_on: date | None = None) -> Row:
    effective = issued_on or date.today()
    variance = variance_report(db, budget_id)
    forecast = forecast_report(db, budget_id, as_of=effective)
    rows = [
        [
            str(row["category"]),
            str(row["month"]),
            format_money(int(row["budget_cents"])),
            "not measured"
            if row["actual_cents"] is None
            else format_money(int(row["actual_cents"])),
            "n/a" if row["variance_cents"] is None else format_money(int(row["variance_cents"])),
            "n/a" if row["favourable"] is None else ("yes" if row["favourable"] else "no"),
        ]
        for row in variance["rows"]
    ]
    forecast_rows = [
        [
            str(row["category"]),
            format_money(int(row["budget_total_cents"])),
            format_money(int(row["actual_elapsed_cents"])),
            format_money(int(row["forecast_cents"])),
            "n/a"
            if row["run_rate_forecast_cents"] is None
            else format_money(int(row["run_rate_forecast_cents"])),
        ]
        for row in forecast["rows"]
    ]
    return new_document(
        db,
        kind="budget_variance",
        title="Budget Variance Report",
        reference=str(variance["reference"]),
        party_name="Internal",
        issued_on=effective,
        meta=[
            ("Budget", str(variance["reference"])),
            ("Status", str(variance["status"])),
            ("Months", ", ".join(variance["months"])),
            ("As of", effective.isoformat()),
        ],
        sections=[
            {
                "heading": "Variance by category and month",
                "table": {
                    "headers": [
                        "Category",
                        "Month",
                        "Budget",
                        "Actual",
                        "Variance",
                        "Favourable",
                    ],
                    "rows": rows,
                },
            },
            {
                "heading": "Rolling forecast",
                "table": {
                    "headers": ["Category", "Budget", "Actual elapsed", "Forecast", "Run-rate"],
                    "rows": forecast_rows,
                },
            },
        ],
        totals=[
            ("Budget surplus", int(variance["budget_surplus_cents"])),
            ("Actual surplus", int(variance["actual_surplus_cents"])),
        ],
        notes=[
            "Actuals are operational records, not accounting entries; "
            "unmeasured categories say so rather than showing zero."
        ],
    )

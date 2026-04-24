"""Simulation summary document: one stored run, stated exactly.

The document repeats the run's projection label and assumptions
verbatim -- a projection quoted without them reads like a booking,
which is the one thing it must never do.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    table_section,
)
from standfast.money import format_money
from standfast.simulation import get_run
from standfast.store import Database, Row


def simulation_summary_document(db: Database, run_id: int, *, issued_on: date | None = None) -> Row:
    run = get_run(db, run_id)
    utilisation = run["utilisation_bp"]
    sections: list[Row] = [
        table_section(
            "Projection",
            ["Measure", "Amount"],
            [
                ["Baseline revenue", format_money(int(run["baseline_revenue_cents"]))],
                ["Projected revenue", format_money(int(run["projected_revenue_cents"]))],
                ["Revenue delta", format_money(int(run["revenue_delta_cents"]))],
                ["Purchase cost", format_money(int(run["purchase_cost_cents"]))],
                ["Net benefit", format_money(int(run["net_benefit_cents"]))],
                [
                    "Fleet utilisation (basis points)",
                    "n/a (no fleet)" if utilisation is None else str(utilisation),
                ],
                ["Stock-out component lines", str(run["stock_out_lines"])],
            ],
        ),
        table_section(
            "Components",
            ["SKU", "Fleet", "Forecast mean", "Projected mean", "Shortfall"],
            [
                [
                    str(component["sku"]),
                    str(component["fleet_units"]),
                    str(component["forecast_mean_units"]),
                    str(component["projected_mean_units"]),
                    str(component["shortfall_units"]),
                ]
                for component in run["components"]
            ],
        ),
        lines_section(
            "Assumptions",
            [str(text) for text in run["assumptions"]],
        ),
    ]
    return new_document(
        db,
        kind="simulation_summary",
        title="What-if simulation summary (projection)",
        reference=str(run["scenario_reference"]),
        party_name=str(run["scenario_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Scenario", f"{run['scenario_reference']} — {run['scenario_name']}"),
            ("Run", run["id"]),
            ("As of", run["as_of"]),
            ("Price change (basis points)", run["price_change_bp"]),
            ("Demand change (basis points)", run["demand_change_bp"]),
            ("Horizon (weeks)", run["horizon_weeks"]),
            ("Label", run["label"]),
        ),
        sections=sections,
    )

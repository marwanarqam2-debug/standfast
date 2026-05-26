"""Pricing experiment and dismantle plan documents.

The experiment document states the assignment rule and both
arms' exact counts and cents, so the conclusion can be checked
against the numbers it claims. The dismantle document states
the strike sequence and the recovery variance against the
creation snapshot.
"""

from __future__ import annotations

from datetime import date

from standfast.dismantle import get_plan
from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.experiments import get_experiment
from standfast.money import format_money
from standfast.store import Database, Row


def _bp(value: object) -> str:
    return "not stated (empty arm)" if value is None else f"{value} bp"


def experiment_document(db: Database, experiment_id: int, *, issued_on: date | None = None) -> Row:
    """One experiment: hypothesis, arms, decision and apply state."""
    experiment = get_experiment(db, experiment_id)
    return new_document(
        db,
        kind="pricing_experiment",
        title=f"Pricing experiment {experiment['reference']}",
        reference=str(experiment["reference"]),
        party_name=str(experiment["name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Experiment", experiment["reference"]),
            ("Name", experiment["name"]),
            ("Status", experiment["status"]),
            ("Control list", experiment["control_price_list_name"]),
            ("Variant list", experiment["variant_price_list_name"]),
            ("Allocation", f"{experiment['allocation_bp']} bp to variant"),
            ("Salt", experiment["salt"]),
            ("Window", f"{experiment['starts_on']} to {experiment['ends_on']}"),
            ("Created by", experiment["created_by"]),
            ("Concluded by", experiment["concluded_by"]),
            ("Decision", experiment["decision"]),
            ("Applied by", experiment["applied_by"]),
            ("Applied customers", experiment["applied_customer_count"]),
        ),
        sections=[
            lines_section("Hypothesis", [str(experiment["hypothesis"])]),
            table_section(
                "Arms",
                [
                    "Arm",
                    "Assigned",
                    "With outcome",
                    "Outcomes",
                    "Conversion",
                    "Revenue",
                    "Revenue per assigned",
                ],
                [
                    [
                        str(arm["arm"]),
                        str(arm["assigned_customers"]),
                        str(arm["customers_with_outcome"]),
                        str(arm["outcome_count"]),
                        _bp(arm["conversion_bp"]),
                        format_money(int(arm["revenue_cents"])),
                        (
                            "not stated (empty arm)"
                            if arm["revenue_per_assigned_cents"] is None
                            else format_money(int(arm["revenue_per_assigned_cents"]))
                        ),
                    ]
                    for arm in experiment["arms"]
                ],
            ),
            lines_section(
                "Assignment rule",
                [
                    "bucket = sha256(salt:experiment_id:customer_id) first"
                    " 8 bytes mod 10000; below allocation is variant.",
                    "Assignment alone repriced nobody; only an explicit"
                    " apply after an adopt conclusion moves variant"
                    " customers onto the variant list.",
                ],
            ),
        ],
        totals=[
            (
                "Variant revenue",
                int(experiment["arms"][1]["revenue_cents"]),
            ),
            (
                "Control revenue",
                int(experiment["arms"][0]["revenue_cents"]),
            ),
        ],
        notes=notes_with(
            experiment["conclusion"] and f"Conclusion: {experiment['conclusion']}",
            experiment["notes"],
        ),
    )


def dismantle_plan_document(db: Database, plan_id: int, *, issued_on: date | None = None) -> Row:
    """One dismantle plan: strike sequence and recovery variance."""
    plan = get_plan(db, plan_id, as_of=issued_on)
    recovery = plan["recovery"]
    return new_document(
        db,
        kind="dismantle_plan",
        title=f"Dismantle plan {plan['reference']}",
        reference=str(plan["reference"]),
        party_name=str(plan["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Plan", plan["reference"]),
            ("Name", plan["name"]),
            ("Hire", plan["hire_reference"]),
            ("Customer", plan["customer_name"]),
            ("Status", plan["status"]),
            ("Planned", f"{plan['planned_start']} to {plan['planned_end']}"),
            ("Progress", f"{plan['progress_bp']} bp"),
            ("Created by", plan["created_by"]),
            ("Completed by", plan["completed_by"]),
        ),
        sections=[
            table_section(
                "Strike sequence",
                ["Seq", "Kind", "Title", "Weight bp", "Planned end", "Status"],
                [
                    [
                        str(step["sequence"]),
                        str(step["kind"]),
                        str(step["title"]),
                        str(step["weight_bp"]),
                        str(step["planned_end"]),
                        str(step["status"]),
                    ]
                    for step in plan["steps"]
                ],
            ),
            table_section(
                "Component recovery",
                [
                    "SKU",
                    "Issued",
                    "Forecast",
                    "Recovered",
                    "Damaged",
                    "Lost",
                    "Variance",
                    "Shortfall",
                ],
                [
                    [
                        str(line["sku"]),
                        str(line["issued_quantity"]),
                        str(line["forecast_quantity"]),
                        "not recorded"
                        if line["recovered_quantity"] is None
                        else str(line["recovered_quantity"]),
                        "not recorded"
                        if line["damaged_quantity"] is None
                        else str(line["damaged_quantity"]),
                        "not recorded"
                        if line["lost_quantity"] is None
                        else str(line["lost_quantity"]),
                        "not recorded"
                        if line["variance_quantity"] is None
                        else str(line["variance_quantity"]),
                        "not recorded"
                        if line["shortfall_quantity"] is None
                        else str(line["shortfall_quantity"]),
                    ]
                    for line in plan["recovery_lines"]
                ],
            ),
            lines_section(
                "Recovery totals",
                [
                    f"Issued {recovery['issued_quantity']}, forecast"
                    f" {recovery['forecast_quantity']}, recovered"
                    f" {recovery['recovered_quantity']}, damaged"
                    f" {recovery['damaged_quantity']}, lost"
                    f" {recovery['lost_quantity']}.",
                    f"Variance {recovery['variance_quantity']} units against"
                    f" forecast; shortfall {recovery['shortfall_quantity']}"
                    " units unaccounted.",
                ],
            ),
        ],
        notes=notes_with(
            plan["notes"],
            "Issued quantities are the outstanding snapshot taken at plan"
            " creation; accounted units never exceed issued units.",
        ),
    )

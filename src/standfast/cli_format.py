"""Text and JSON output formatting for the CLI.

JSON is the machine contract; text is for the person at the terminal.
Money fields (``*_cents``) print as decimal amounts, nested records
(invoice lines, payments, statement entries, ageing buckets) print
indented under their parent, and hire lines keep their compact
``line SKU xN`` form.
"""

from __future__ import annotations

import json
from typing import Any

from standfast.money import format_money
from standfast.store import Row


def emit(payload: Any, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    elif isinstance(payload, list):
        for row in payload:
            print(format_row(row))
        if not payload:
            print("(none)")
    elif isinstance(payload, dict):
        print(format_row(payload))
    else:
        print(payload)


_NESTED_LABELS = {
    "members": "member",
    "defects": "defect",
    "lines": "line",
    "payments": "payment",
    "credit_notes": "credit_note",
    "entries": "entry",
    "buckets": "bucket",
    "invoices": "invoice",
    "items": "item",
    "stock": "stock",
    "allocations": "allocation",
    "trips": "trip",
    "returns": "return",
    "hazards": "hazard",
    "actions": "action",
    "gaps": "gap",
    "rows": "row",
    "errors": "error",
    "adjustments": "adjustment",
    "problems": "problem",
    "warnings": "warning",
    "months": "month",
    "days": "day",
    "customers": "customer",
    "categories": "category",
    "components": "component",
    "crews": "crew",
    "vehicles": "vehicle",
    "locations": "location",
    "located": "pool",
    "suggested": "suggested_crew",
    "rejected": "rejected_crew",
    "suggested_crews": "suggested_crew",
    "blocked_days": "blocked_day",
    "jobs": "job",
    "deliveries": "delivery",
    "inspections_due": "inspection_due",
    "permits_expiring": "permit_expiring",
    "maintenance_due": "maintenance_due",
    "crew_away": "away",
    "unavailable": "unavailable",
    "diary_clashes": "diary_clash",
}


def format_row(row: Row) -> str:
    """One record as ``key=value`` pairs, nested records indented below.

    Money fields (``*_cents``) print as decimal amounts. Hire lines
    keep their compact ``line SKU xN`` form; invoice lines, payments,
    statement entries and ageing buckets print generically, so a new
    nested record needs no formatter change.
    """
    parts = []
    for key, value in row.items():
        if key == "inspection" and isinstance(value, dict):
            details = " ".join(f"{k}={v}" for k, v in value.items() if k != "defects")
            parts.append(f"\n  inspection {details}")
            for defect in value.get("defects", []):
                details = " ".join(f"{k}={v}" for k, v in defect.items())
                parts.append(f"\n  defect {details}")
        elif (
            key == "lines"
            and isinstance(value, list)
            and value
            and "sku" in value[0]
            and "outstanding" in value[0]
        ):
            for line in value:
                parts.append(
                    f"\n  line {line['sku']} x{line['quantity']}"
                    f" outstanding={line['outstanding']}"
                    f" rate={format_money(int(line['weekly_rate_cents']))}/week"
                )
        elif isinstance(value, list) and value and not isinstance(value[0], dict):
            parts.append(f"{key}=" + "; ".join(str(item) for item in value))
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            label = _NESTED_LABELS.get(key, key)
            for item in value:
                parts.append(f"\n  {label} {format_row(item)}")
        elif isinstance(value, dict):
            parts.append(f"{key}: {format_row(value)}")
        elif key.endswith("_cents") and isinstance(value, int):
            parts.append(f"{key[:-6]}={format_money(value)}")
        else:
            parts.append(f"{key}={value}")
    return " ".join(parts)

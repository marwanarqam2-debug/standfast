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


# Nested-list labels are derived from the key (``lines`` -> ``line``,
# ``categories`` -> ``category``, ``diary_clashes`` -> ``diary_clash``,
# ``inspections_due`` -> ``inspection_due``); only genuinely irregular
# names are listed here. A new nested record needs no formatter change.
_LABEL_EXCEPTIONS = {
    "stock": "stock",
    "located": "pool",
    "suggested": "suggested_crew",
    "rejected": "rejected_crew",
    "crew_away": "away",
    "unavailable": "unavailable",
    "maintenance_due": "maintenance_due",
}


def _nested_label(key: str) -> str:
    if key in _LABEL_EXCEPTIONS:
        return _LABEL_EXCEPTIONS[key]
    if key.endswith("ies"):
        return key[:-3] + "y"
    if key.endswith(("ses", "ches", "shes", "xes", "zes")):
        return key[:-2]
    if "s_" in key:
        return key.replace("s_", "_", 1)
    if key.endswith("s"):
        return key[:-1]
    return key


def _pairs(row: Row, *, exclude: str | None = None) -> str:
    return " ".join(f"{key}={value}" for key, value in row.items() if key != exclude)


def _hire_lines(key: str, value: Any) -> bool:
    return (
        key == "lines"
        and isinstance(value, list)
        and bool(value)
        and "sku" in value[0]
        and "outstanding" in value[0]
    )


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
            parts.append(f"\n  inspection {_pairs(value, exclude='defects')}")
            parts.extend(f"\n  defect {_pairs(defect)}" for defect in value.get("defects", []))
        elif _hire_lines(key, value):
            for line in value:
                parts.append(
                    f"\n  line {line['sku']} x{line['quantity']}"
                    f" outstanding={line['outstanding']}"
                    f" rate={format_money(int(line['weekly_rate_cents']))}/week"
                )
        elif isinstance(value, list) and value and not isinstance(value[0], dict):
            parts.append(f"{key}=" + "; ".join(str(item) for item in value))
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            label = _nested_label(key)
            for item in value:
                parts.append(f"\n  {label} {format_row(item)}")
        elif isinstance(value, dict):
            parts.append(f"{key}: {format_row(value)}")
        elif key.endswith("_cents") and isinstance(value, int):
            parts.append(f"{key[:-6]}={format_money(value)}")
        else:
            parts.append(f"{key}={value}")
    return " ".join(parts)

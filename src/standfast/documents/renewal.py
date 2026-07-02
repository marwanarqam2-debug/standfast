"""Insurance renewal case document.

States the expiring policy, every quote recorded, and the
decision, so the file shows cover was renewed deliberately --
or declined, lapsed or cancelled with a named decider -- rather
than by oversight.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import meta_pairs, new_document, notes_with, table_section
from standfast.money import format_money
from standfast.renewal_reports import renewal_quote_comparison
from standfast.renewals import get_renewal_case
from standfast.store import Database, Row


def renewal_case_document(db: Database, case_id: int, *, issued_on: date | None = None) -> Row:
    """One renewal case: expiring policy, quotes and decision."""
    case = get_renewal_case(db, case_id)
    comparison = renewal_quote_comparison(db, case_id)
    quotes = comparison["quotes"]
    accepted = next((q for q in quotes if q["id"] == case["accepted_quote_id"]), None)
    totals: list[tuple[str, int]] = [("Expiring premium", int(case["policy_premium_cents"]))]
    if accepted is not None:
        totals.append(("Accepted premium", int(accepted["premium_cents"])))
    return new_document(
        db,
        kind="renewal_case",
        title=f"Insurance renewal case {case['reference']}",
        reference=str(case["reference"]),
        party_name=str(case["policy_insurer"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Case", case["reference"]),
            ("Policy", case["policy_reference"]),
            ("Kind", case["policy_kind"]),
            ("Insurer", case["policy_insurer"]),
            ("Policy valid to", case["policy_valid_to"]),
            ("Due on", case["due_on"]),
            ("Opened by", case["opened_by"]),
            ("Opened on", case["opened_on"]),
            ("Status", case["status"]),
            ("Decided by", case["decided_by"]),
            ("Decided on", case["decided_on"]),
            ("Successor policy", case["successor_reference"]),
        ),
        sections=[
            table_section(
                "Quotes recorded",
                [
                    "Insurer",
                    "Policy number",
                    "Valid from",
                    "Valid to",
                    "Cover limit",
                    "Excess",
                    "Premium",
                    "Premium delta",
                ],
                [
                    [
                        str(q["insurer"]),
                        str(q["policy_number"] or "-"),
                        str(q["valid_from"]),
                        str(q["valid_to"]),
                        format_money(int(q["cover_limit_cents"])),
                        format_money(int(q["excess_cents"])),
                        format_money(int(q["premium_cents"])),
                        format_money(int(q["premium_delta_cents"])),
                    ]
                    for q in quotes
                ],
            ),
        ],
        totals=totals,
        notes=notes_with(
            case["decision_reason"] and f"Decision reason: {case['decision_reason']}",
            case["notes"],
            "Acceptance is segregated from whoever opened the case and "
            "creates the successor policy in the same transaction.",
        ),
    )

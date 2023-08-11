"""Nested label derivation keeps the old hand-written labels."""

from __future__ import annotations

from standfast.cli_format import _nested_label, format_row

EXPECTED = {
    "members": "member",
    "lines": "line",
    "credit_notes": "credit_note",
    "entries": "entry",
    "categories": "category",
    "deliveries": "delivery",
    "diary_clashes": "diary_clash",
    "inspections_due": "inspection_due",
    "permits_expiring": "permit_expiring",
    "blocked_days": "blocked_day",
    "suggested_crews": "suggested_crew",
    "stock": "stock",
    "located": "pool",
    "suggested": "suggested_crew",
    "rejected": "rejected_crew",
    "crew_away": "away",
    "unavailable": "unavailable",
    "maintenance_due": "maintenance_due",
    "scan_events": "scan_event",
    "kit_applications": "kit_application",
    "reasons": "reason",
}


def test_nested_labels() -> None:
    for key, label in EXPECTED.items():
        assert _nested_label(key) == label, key


def test_format_row_nested_and_money() -> None:
    text = format_row({"id": 1, "total_cents": 12345, "lines": [{"sku": "TUBE-3", "quantity": 2}]})
    assert "total=123.45" in text
    assert "line sku=TUBE-3 quantity=2" in text

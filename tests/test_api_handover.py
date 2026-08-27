"""API: handover and supplier methods are registered and closed."""

from __future__ import annotations

from standfast.api_methods import METHODS


def test_handover_and_supplier_methods_registered() -> None:
    expected = {
        "handover.draft",
        "handover.list",
        "handover.get",
        "handover.issue",
        "handover.revoke",
        "handover.live",
        "handover.expiring",
        "handover.summary",
        "supplier.scorecard",
        "supplier.ranking",
        "supplier_review.open",
        "supplier_review.list",
        "supplier_review.get",
        "supplier_review.decide",
        "supplier_review.cancel",
        "supplier_review.summary",
        "supplier_review.ageing",
    }
    assert expected <= set(METHODS)
    assert len(METHODS) == 328

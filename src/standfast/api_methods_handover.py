"""API methods for handover certificates and supplier performance."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.handover import (
    create_handover_draft,
    get_handover,
    handover_expiring,
    handover_summary,
    issue_handover,
    list_handovers,
    live_handover,
    revoke_handover,
)
from standfast.supplier_performance import (
    cancel_supplier_review,
    decide_supplier_review,
    get_supplier_review,
    list_supplier_reviews,
    open_supplier_review,
    supplier_ranking,
    supplier_review_ageing,
    supplier_review_summary,
    supplier_scorecard,
)

m = bind_service

HANDOVER_METHODS: MethodTable = {
    "handover.draft": m(create_handover_draft, "draft a handover certificate for a live hire"),
    "handover.list": m(list_handovers, "handover certificates by status or hire"),
    "handover.get": m(get_handover, "one certificate with derived state"),
    "handover.issue": m(issue_handover, "issue against tag and inspection, signatories named"),
    "handover.revoke": m(revoke_handover, "revoke an issued certificate with a reason"),
    "handover.live": m(live_handover, "the hire's live certificate or stated absence"),
    "handover.expiring": m(handover_expiring, "issued certificates expiring in a window"),
    "handover.summary": m(handover_summary, "certificates by derived state, uncovered hires"),
    "supplier.scorecard": m(supplier_scorecard, "exact lead, quality and price scorecard"),
    "supplier.ranking": m(supplier_ranking, "suppliers ranked by derived score"),
    "supplier_review.open": m(open_supplier_review, "open a review, snapshotting the score"),
    "supplier_review.list": m(list_supplier_reviews, "review cases by status or supplier"),
    "supplier_review.get": m(get_supplier_review, "one case with today's scorecard"),
    "supplier_review.decide": m(decide_supplier_review, "segregated decision with a reason"),
    "supplier_review.cancel": m(cancel_supplier_review, "cancel an open review with a reason"),
    "supplier_review.summary": m(supplier_review_summary, "review counts and open cases"),
    "supplier_review.ageing": m(supplier_review_ageing, "open reviews by age bucket"),
}

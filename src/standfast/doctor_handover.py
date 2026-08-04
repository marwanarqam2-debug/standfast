"""Doctor checks for handover certificates and supplier reviews."""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

HANDOVER_SPECS: tuple[CheckSpec, ...] = (
    (
        "handover_coherence",
        "SELECT (SELECT COUNT(*) FROM handover_certificates hc"
        "   JOIN scaffold_tags t ON t.id = hc.tag_id"
        "   WHERE t.hire_id != hc.hire_id)"
        " + (SELECT COUNT(*) FROM handover_certificates hc"
        "   JOIN inspections i ON i.id = hc.inspection_id"
        "   WHERE i.hire_id != hc.hire_id"
        "    OR hc.expires_on != i.next_due_date"
        "    OR hc.inspection_result != i.result)"
        " + (SELECT COUNT(*) FROM handover_certificates"
        "   WHERE status != 'draft'"
        "    AND lower(issuer_name) = lower(receiver_name))"
        " + (SELECT COUNT(*) FROM ("
        "     SELECT hire_id FROM handover_certificates"
        "     WHERE status = 'issued' AND expires_on >= date('now')"
        "     GROUP BY hire_id HAVING COUNT(*) > 1)) AS n",
        "certificates agree with their tag, inspection and expiry;"
        " signatories differ; one live certificate per hire",
        "{n} handover certificate(s) incoherent with tag or inspection",
    ),
    (
        "supplier_review_coherence",
        "SELECT (SELECT COUNT(*) FROM supplier_review_cases"
        "   WHERE status = 'decided' AND decided_by = opened_by)"
        " + (SELECT COUNT(*) FROM ("
        "     SELECT supplier_id FROM supplier_review_cases"
        "     WHERE status = 'open' GROUP BY supplier_id HAVING COUNT(*) > 1))"
        " + (SELECT COUNT(*) FROM goods_receipt_lines"
        "   WHERE rejected_quantity > quantity) AS n",
        "review decisions are segregated, one open review per supplier,"
        " rejects never exceed receipts",
        "{n} supplier review or reject record(s) incoherent",
    ),
)

"""Doctor checks for insurance renewals and customer health."""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

RENEWAL_SPECS: tuple[CheckSpec, ...] = (
    (
        "renewal_case_coherence",
        "SELECT (SELECT COUNT(*) FROM insurance_renewal_cases c"
        "   JOIN insurance_policies p ON p.id = c.policy_id"
        "   WHERE c.due_on != p.valid_to)"
        " + (SELECT COUNT(*) FROM insurance_renewal_cases c"
        "   JOIN insurance_renewal_quotes q ON q.id = c.accepted_quote_id"
        "   WHERE q.case_id != c.id)"
        " + (SELECT COUNT(*) FROM insurance_renewal_cases c"
        "   JOIN insurance_policies s ON s.id = c.successor_policy_id"
        "   JOIN insurance_policies p ON p.id = c.policy_id"
        "   WHERE s.kind != p.kind OR s.valid_from <= p.valid_to)"
        " + (SELECT COUNT(*) FROM insurance_renewal_quotes q"
        "   JOIN insurance_renewal_cases c ON c.id = q.case_id"
        "   JOIN insurance_policies p ON p.id = c.policy_id"
        "   WHERE q.valid_from <= p.valid_to) AS n",
        "case due dates match policies; accepted quotes and successors"
        " belong to the case and start after expiry",
        "{n} renewal record(s) incoherent with policy, quote or successor",
    ),
    (
        "customer_health_coherence",
        "SELECT COUNT(*) AS n FROM customer_health_snapshots"
        " WHERE (score_bp >= 8000) != (band = 'strong')"
        " OR (score_bp >= 6000 AND score_bp < 8000) != (band = 'stable')"
        " OR (score_bp >= 4000 AND score_bp < 6000) != (band = 'watch')"
        " OR (score_bp < 4000) != (band = 'at_risk')",
        "snapshot bands match their stored scores",
        "{n} health snapshot(s) whose band disagrees with the score",
    ),
)

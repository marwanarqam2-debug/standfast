"""Doctor checks for testing, fleet and service-request integrity.

Split from :mod:`standfast.doctor` so neither module grows past
the size cap; the spec shape is doctor's ``CheckSpec`` tuple of
(name, counting SQL, ok detail, problem detail with ``{n}``).
"""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

OPERATIONS_SPECS: tuple[CheckSpec, ...] = (
    (
        "component_test_quantities",
        "SELECT COUNT(*) AS n FROM component_tests"
        " WHERE quantity_passed + quantity_failed != quantity_tested"
        " OR quantity_tested <= 0 OR quantity_failed < 0",
        "every batch test's passed + failed equals tested",
        "{n} batch test(s) whose quantities do not add up",
    ),
    (
        "component_test_regime_consistency",
        "SELECT COUNT(*) AS n FROM component_tests t"
        " JOIN test_regimes r ON r.id = t.regime_id"
        " JOIN components c ON c.id = t.component_id"
        " WHERE t.kind != r.kind OR t.method != r.method"
        " OR (r.component_id IS NOT NULL AND r.component_id != t.component_id)"
        " OR (r.category IS NOT NULL AND r.category != c.category)",
        "every regime test matches its regime's kind, method and target",
        "{n} batch test(s) inconsistent with their test regime",
    ),
)

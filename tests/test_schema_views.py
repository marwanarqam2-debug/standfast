"""The availability view builder must not rewrite history.

Migrations 19, 26 and 38 shipped with literal copies of the view;
they now build it from :mod:`standfast.schema_views`. The shipped
SQL is pinned by hash so the consolidation can never silently
change what an existing database already applied.
"""

from __future__ import annotations

import hashlib

from standfast.migrations import MIGRATIONS
from standfast.schema_views import availability_view

_SHIPPED = {
    19: "6d27490f6f3c0dcf4cd85023c22f8d23a489ac3890560c0fb0d01064805dea6a",
    26: "f17e0ee5a8ce694e2911b4424bdd25bab9d30f25aadae157777388c8dca94792",
    38: "df9f5eadfc76c76f4986f84e82aecc24ac4bd17a725ef0deb129bf1a525311c0",
}


def test_view_rebuild_migrations_are_byte_identical() -> None:
    by_number = dict(MIGRATIONS)
    for number, digest in _SHIPPED.items():
        actual = hashlib.sha256(by_number[number].encode()).hexdigest()
        assert actual == digest, f"migration {number} SQL changed"


def test_view_pools_join_in_historical_order() -> None:
    cross_only = availability_view(cross_hire=True, hire_purchase=False, quarantine=False)
    assert "AS cross_hired" in cross_only
    assert "hp_committed" not in cross_only
    assert "stock_quarantined" not in cross_only
    full = availability_view(cross_hire=True, hire_purchase=True, quarantine=True)
    assert "AS hp_committed" in full
    assert "stock_quarantined" in full
    for sql in (cross_only, full):
        assert sql.startswith("DROP VIEW component_availability;\n")
        assert sql.endswith("FROM components c;\n")
        assert "AS owned_available" in sql
        assert "AS available" in sql

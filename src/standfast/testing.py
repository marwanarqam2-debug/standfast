"""Component testing: regimes, batch test records, quarantine.

A regime says how often a component (or a whole category) must be
tested, by what kind of test and method, and what sample share of
the yard pool a batch must cover. A batch record is one testing
session over units drawn from one pool:

- from ``serviceable``: passed units stay serviceable, failed units
  move into quarantine;
- from ``quarantine`` (a retest after repair or cleaning): passed
  units return to serviceable, failed units stay quarantined.

The pool move and the record commit together, so availability and
the certificate always agree. Units committed to live hires or
hire-purchase agreements are not in the yard and cannot be tested;
the serviceable draw is capped at owned-available stock.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.components import CATEGORIES, component_row
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)

TEST_KINDS = ("visual", "dimensional", "load", "proof", "torque", "electrical", "other")
REGIME_STATUSES = ("active", "retired")
SOURCE_POOLS = ("serviceable", "quarantine")


def _regime_row(conn: sqlite3.Connection, regime_id: int) -> Row:
    return require_row(
        conn,
        "SELECT r.*, c.sku AS component_sku FROM test_regimes r"
        " LEFT JOIN components c ON c.id = r.component_id WHERE r.id = ?",
        (regime_id,),
        f"test regime {regime_id} does not exist",
        code="test_regime_not_found",
    )


def create_regime(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    kind: str,
    method: str,
    interval_days: int,
    sku: str | None = None,
    category: str | None = None,
    sample_bp: int = 10000,
    notes: str | None = None,
) -> Row:
    """Create a regime for one component or one category, never both."""
    actor = require_actor(actor)
    clean_code = require_text(code, field="regime code", max_length=64).upper()
    clean_name = require_text(name, field="regime name")
    clean_kind = require_choice(kind, TEST_KINDS, field="test kind")
    clean_method = require_text(method, field="test method", max_length=500)
    require_positive_int(interval_days, field="interval days")
    if interval_days > 3650:
        raise ValidationError("interval days must be at most 3650", code="interval_too_long")
    if not 1 <= sample_bp <= 10000:
        raise ValidationError(
            "sample must be between 1 and 10000 basis points", code="sample_bp_invalid"
        )
    if (sku is None) == (category is None):
        raise ValidationError(
            "a regime targets exactly one of --sku or --category",
            code="regime_target_invalid",
        )
    clean_category = (
        require_choice(category, CATEGORIES, field="category") if category is not None else None
    )
    with db.transaction() as conn:
        component_id: int | None = None
        if sku is not None:
            component_id = int(component_row(conn, require_sku(sku))["id"])
        existing = fetch_one(conn, "SELECT id FROM test_regimes WHERE code = ?", (clean_code,))
        if existing is not None:
            raise ConflictError(f"test regime code {clean_code} already exists", code="code_exists")
        clash = fetch_one(
            conn,
            "SELECT id, code FROM test_regimes WHERE status = 'active' AND kind = ?"
            " AND ((? IS NOT NULL AND component_id = ?)"
            "      OR (? IS NOT NULL AND category = ?))",
            (clean_kind, component_id, component_id, clean_category, clean_category),
        )
        if clash is not None:
            target = sku or clean_category
            raise ConflictError(
                f"active regime {clash['code']} already covers {clean_kind} testing"
                f" for {target}; retire it first",
                code="regime_exists",
            )
        cursor = conn.execute(
            "INSERT INTO test_regimes (code, name, component_id, category, kind,"
            " method, interval_days, sample_bp, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                component_id,
                clean_category,
                clean_kind,
                clean_method,
                interval_days,
                sample_bp,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        regime_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="test_regime.create",
            entity_type="test_regime",
            entity_id=regime_id,
            detail={"code": clean_code, "kind": clean_kind, "sku": sku, "category": clean_category},
        )
        row = _regime_row(conn, regime_id)
    return row


def list_regimes(
    db: Database, *, status: str | None = None, category: str | None = None
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT r.*, c.sku AS component_sku FROM test_regimes r"
        " LEFT JOIN components c ON c.id = r.component_id",
        filters={
            "r.status = ?": choice_or_none(status, REGIME_STATUSES, field="status"),
            "r.category = ?": choice_or_none(category, CATEGORIES, field="category"),
        },
        suffix=" ORDER BY r.code",
    )


def get_regime(db: Database, regime_id: int) -> Row:
    with db.read() as conn:
        return _regime_row(conn, regime_id)


def retire_regime(db: Database, *, actor: str, regime_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _regime_row(conn, regime_id)
        if row["status"] == "retired":
            raise StateError(f"test regime {row['code']} is already retired", code="regime_retired")
        conn.execute(
            "UPDATE test_regimes SET status = 'retired', retired_by = ?,"
            " retired_at = ? WHERE id = ?",
            (actor, db.now_iso(), regime_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="test_regime.retire",
            entity_type="test_regime",
            entity_id=regime_id,
            detail={"code": row["code"]},
        )
        updated = _regime_row(conn, regime_id)
    return updated


def applicable_regimes(conn: sqlite3.Connection, component: Row) -> list[Row]:
    """Active regimes covering a component, specific before category.

    When both a component regime and a category regime exist for the
    same kind, the component regime governs and the category one is
    shadowed for this component (stated in the due report).
    """
    rows = fetch_all(
        conn,
        "SELECT * FROM test_regimes WHERE status = 'active'"
        " AND (component_id = ? OR category = ?)"
        " ORDER BY (component_id IS NULL), kind, code",
        (component["id"], component["category"]),
    )
    seen: set[str] = set()
    governing: list[Row] = []
    for row in rows:
        if str(row["kind"]) in seen:
            continue
        seen.add(str(row["kind"]))
        governing.append(row)
    return governing


def _test_row(conn: sqlite3.Connection, test_id: int) -> Row:
    return require_row(
        conn,
        "SELECT t.*, c.sku, c.name AS component_name, c.category,"
        " r.code AS regime_code FROM component_tests t"
        " JOIN components c ON c.id = t.component_id"
        " LEFT JOIN test_regimes r ON r.id = t.regime_id WHERE t.id = ?",
        (test_id,),
        f"component test {test_id} does not exist",
        code="component_test_not_found",
    )


def record_test(
    db: Database,
    *,
    actor: str,
    sku: str,
    quantity_tested: int,
    quantity_failed: int,
    tester: str,
    tested_on: date | None = None,
    regime_id: int | None = None,
    kind: str | None = None,
    method: str | None = None,
    source_pool: str = "serviceable",
    notes: str | None = None,
) -> Row:
    """Record one batch test and move failed/passed units atomically.

    With ``regime_id`` the kind and method come from the regime (and
    must not be contradicted); without one both are required, for
    ad-hoc tests outside a regime.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_tester = require_text(tester, field="tester", max_length=100)
    require_positive_int(quantity_tested, field="quantity tested")
    if quantity_failed < 0 or quantity_failed > quantity_tested:
        raise ValidationError(
            f"quantity failed must be between 0 and {quantity_tested}",
            code="quantity_failed_invalid",
        )
    clean_pool = require_choice(source_pool, SOURCE_POOLS, field="source pool")
    effective = tested_on or date.today()
    with db.transaction() as conn:
        component = component_row(conn, clean_sku)
        availability = require_row(
            conn,
            "SELECT * FROM component_availability WHERE id = ?",
            (component["id"],),
            f"component {clean_sku} does not exist",
            code="component_not_found",
        )
        clean_kind: str
        clean_method: str
        if regime_id is not None:
            regime = _regime_row(conn, regime_id)
            if regime["status"] != "active":
                raise StateError(f"test regime {regime['code']} is retired", code="regime_retired")
            covers = regime["component_id"] == component["id"] or (
                regime["category"] is not None and regime["category"] == component["category"]
            )
            if not covers:
                raise ValidationError(
                    f"regime {regime['code']} does not cover component {clean_sku}",
                    code="regime_not_applicable",
                )
            clean_kind = str(regime["kind"])
            clean_method = str(regime["method"])
            if (
                kind is not None
                and require_choice(kind, TEST_KINDS, field="test kind") != clean_kind
            ):
                raise ValidationError(
                    f"kind {kind} contradicts regime kind {clean_kind}",
                    code="test_kind_mismatch",
                )
            if method is not None and require_text(method, field="test method") != clean_method:
                raise ValidationError(
                    "method contradicts the regime method", code="test_method_mismatch"
                )
        else:
            if kind is None or method is None:
                raise ValidationError(
                    "an ad-hoc test needs both --kind and --method (or --regime-id)",
                    code="test_kind_required",
                )
            clean_kind = require_choice(kind, TEST_KINDS, field="test kind")
            clean_method = require_text(method, field="test method", max_length=500)
        if clean_pool == "serviceable":
            drawable = int(availability["owned_available"])
            if quantity_tested > drawable:
                raise ConflictError(
                    f"only {drawable} serviceable unit(s) of {clean_sku} are in the"
                    " yard to test (committed, damaged, lost and quarantined units"
                    " are not drawable)",
                    code="test_exceeds_serviceable",
                )
            delta = quantity_failed
        else:
            drawable = int(component["stock_quarantined"])
            if quantity_tested > drawable:
                raise ConflictError(
                    f"only {drawable} quarantined unit(s) of {clean_sku} await retest",
                    code="test_exceeds_quarantine",
                )
            delta = -(quantity_tested - quantity_failed)
        cursor = conn.execute(
            "INSERT INTO component_tests (reference, component_id, regime_id, kind,"
            " method, tested_on, source_pool, quantity_tested, quantity_passed,"
            " quantity_failed, tester, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                component["id"],
                regime_id,
                clean_kind,
                clean_method,
                effective.isoformat(),
                clean_pool,
                quantity_tested,
                quantity_tested - quantity_failed,
                quantity_failed,
                clean_tester,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        test_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "component_tests", test_id, "TEST")
        if delta:
            conn.execute(
                "UPDATE components SET stock_quarantined = stock_quarantined + ? WHERE id = ?",
                (delta, component["id"]),
            )
        db.audit(
            conn,
            actor=actor,
            action="component_test.record",
            entity_type="component_test",
            entity_id=test_id,
            detail={
                "reference": reference,
                "sku": clean_sku,
                "kind": clean_kind,
                "source_pool": clean_pool,
                "tested": quantity_tested,
                "failed": quantity_failed,
                "quarantine_delta": delta,
            },
        )
        row = _test_row(conn, test_id)
        row["stock_quarantined"] = int(component["stock_quarantined"]) + delta
    return row


def get_test(db: Database, test_id: int) -> Row:
    with db.read() as conn:
        return _test_row(conn, test_id)


def list_tests(
    db: Database,
    *,
    sku: str | None = None,
    kind: str | None = None,
    source_pool: str | None = None,
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT t.*, c.sku, c.name AS component_name, c.category,"
        " r.code AS regime_code FROM component_tests t"
        " JOIN components c ON c.id = t.component_id"
        " LEFT JOIN test_regimes r ON r.id = t.regime_id",
        filters={
            "c.sku = ?": require_sku(sku) if sku is not None else None,
            "t.kind = ?": choice_or_none(kind, TEST_KINDS, field="test kind"),
            "t.source_pool = ?": choice_or_none(source_pool, SOURCE_POOLS, field="source pool"),
        },
        suffix=" ORDER BY t.tested_on DESC, t.id DESC",
    )


def next_due(last_tested_on: date | None, interval_days: int) -> date | None:
    """Due date after a test; never tested means due now (``None``)."""
    if last_tested_on is None:
        return None
    return last_tested_on + timedelta(days=interval_days)

"""Configured deduction rules: exact amounts, caps, guards."""

from __future__ import annotations

import pytest

from standfast.deductions import (
    add_deduction_rule,
    archive_deduction_rule,
    deduction_amount,
    list_deduction_rules,
)
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database


def test_bp_amount_rounds_half_up_and_caps(db: Database) -> None:
    rule = add_deduction_rule(
        db,
        actor="sam",
        code="PENSION",
        name="Pension (configured)",
        kind="bp",
        rate_bp=500,
    )
    assert deduction_amount(rule, 10_050) == 503  # 502.5 -> 503
    capped = add_deduction_rule(
        db,
        actor="sam",
        code="LEVY",
        name="Levy",
        kind="bp",
        rate_bp=2000,
        cap_cents=1_000,
    )
    assert deduction_amount(capped, 100_000) == 1_000
    flat = add_deduction_rule(
        db,
        actor="sam",
        code="UNION",
        name="Union dues",
        kind="flat",
        flat_cents=250,
    )
    assert deduction_amount(flat, 10_000) == 250


def test_rule_validation(db: Database) -> None:
    with pytest.raises(ValidationError):
        add_deduction_rule(db, actor="sam", code="X", name="X", kind="bp")
    with pytest.raises(ValidationError):
        add_deduction_rule(
            db, actor="sam", code="X", name="X", kind="bp", rate_bp=100, flat_cents=1
        )
    with pytest.raises(ValidationError):
        add_deduction_rule(db, actor="sam", code="X", name="X", kind="flat", flat_cents=-1)
    add_deduction_rule(db, actor="sam", code="X", name="X", kind="flat", flat_cents=1)
    with pytest.raises(ConflictError):
        add_deduction_rule(db, actor="sam", code="X", name="Y", kind="flat", flat_cents=2)


def test_archive_rule(db: Database) -> None:
    rule = add_deduction_rule(db, actor="sam", code="OLD", name="Old", kind="flat", flat_cents=100)
    archived = archive_deduction_rule(db, actor="sam", rule_id=int(rule["id"]))
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        archive_deduction_rule(db, actor="sam", rule_id=int(rule["id"]))
    assert list_deduction_rules(db, status="active") == []

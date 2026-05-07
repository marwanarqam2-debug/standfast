"""Extension request edges: filters, transitions, zero rates, reminders."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.documents.extension import extension_request_document
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.extension_reports import extension_ageing, extension_summary
from standfast.extensions import (
    apply_extension_request,
    approve_extension_request,
    create_extension_request,
    get_extension_request,
    list_extension_requests,
    reject_extension_request,
    withdraw_extension_request,
)
from standfast.hires import add_line, create_hire
from standfast.notification_extensions import run_extension_reminders
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database
from test_extensions import ask, seed


def test_list_filters_refuse_unknown_values(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    ask(db, hire_id)
    with pytest.raises(ValidationError):
        list_extension_requests(db, as_of=date(2026, 1, 12), status="lost")
    with pytest.raises(ValidationError):
        list_extension_requests(db, as_of=date(2026, 1, 12), state="lost")
    assert list_extension_requests(db, as_of=date(2026, 1, 12), hire_id=999) == []
    assert list_extension_requests(db, as_of=date(2026, 1, 12), customer_id=999) == []
    assert len(list_extension_requests(db, as_of=date(2026, 1, 12), status="pending")) == 1
    assert list_extension_requests(db, as_of=date(2026, 1, 12), status="approved") == []


def test_missing_request_refused_everywhere(db: Database) -> None:
    with pytest.raises(NotFoundError):
        get_extension_request(db, 999, as_of=date(2026, 1, 12))
    with pytest.raises(NotFoundError):
        approve_extension_request(db, actor="lee", request_id=999, decided_on=date(2026, 1, 13))
    with pytest.raises(NotFoundError):
        apply_extension_request(db, actor="lee", request_id=999, applied_on=date(2026, 1, 13))


def test_decided_request_cannot_be_decided_or_withdrawn(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id)
    request_id = int(request["id"])
    with pytest.raises(StateError) as pending_apply:
        apply_extension_request(
            db, actor="lee", request_id=request_id, applied_on=date(2026, 1, 13)
        )
    assert pending_apply.value.code == "extension_request_transition_invalid"
    reject_extension_request(
        db,
        actor="lee",
        request_id=request_id,
        decided_on=date(2026, 1, 13),
        decision_reason="no crew",
    )
    with pytest.raises(StateError):
        approve_extension_request(
            db, actor="lee", request_id=request_id, decided_on=date(2026, 1, 14)
        )
    with pytest.raises(StateError):
        withdraw_extension_request(
            db,
            actor="sam",
            request_id=request_id,
            withdrawn_on=date(2026, 1, 14),
            reason="changed mind",
        )


def test_withdraw_needs_a_reason(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id)
    with pytest.raises(ValidationError):
        withdraw_extension_request(
            db,
            actor="sam",
            request_id=int(request["id"]),
            withdrawn_on=date(2026, 1, 13),
            reason=" ",
        )


def test_zero_rate_hire_states_no_variance(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Free Co")
    create_component(
        db,
        actor=actor,
        sku="FREE-1",
        name="Free tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=0,
        replacement_cost_cents=100,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="FREE-1", quantity=2)
    request = create_extension_request(
        db,
        actor="sam",
        hire_id=int(hire["id"]),
        requested_by="Jo",
        requested_on=date(2026, 1, 12),
        requested_end=date(2026, 2, 2),
        reason="keep it",
    )
    assert request["weekly_total_cents"] == 0
    assert request["extension_charge_cents"] == 0
    assert request["rate_variance_bp"] is None
    document = extension_request_document(db, int(request["id"]), issued_on=date(2026, 1, 12))
    assert document["kind"] == "extension_request"


def test_reminders_dedupe_and_expired_split(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    ask(db, hire_id, expires_on=date(2026, 1, 14))
    first = run_extension_reminders(db, actor=actor, as_of=date(2026, 1, 13))
    assert first["queued"] == 1
    again = run_extension_reminders(db, actor=actor, as_of=date(2026, 1, 13))
    assert again["queued"] == 0
    expired = run_extension_reminders(db, actor=actor, as_of=date(2026, 1, 15))
    assert expired["queued"] == 1


def test_empty_reports_state_null_rate(db: Database) -> None:
    ageing = extension_ageing(db, as_of=date(2026, 1, 12))
    assert ageing == []
    summary = extension_summary(db, as_of=date(2026, 1, 12))
    assert summary["approval_rate_bp"] is None
    assert summary["pending_charge_cents"] == 0

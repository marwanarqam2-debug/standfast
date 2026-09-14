"""Handover certificates: gating, signatories, expiry, revocation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, ValidationError
from standfast.handover import (
    create_handover_draft,
    get_handover,
    handover_expiring,
    issue_handover,
    list_handovers,
    live_handover,
    revoke_handover,
)
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.inspections import record_inspection
from standfast.scaffold_tags import create_tag
from standfast.store import Database

START = date(2026, 12, 1)


@pytest.fixture
def hire(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=100)
    row = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=START,
        expected_end_date=date(2027, 2, 1),
    )
    add_line(db, actor=actor, hire_id=int(row["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(row["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(row["id"]))
    return row


def _issue(db: Database, actor: str, certificate_id: int, **overrides: object) -> dict:
    kwargs: dict[str, object] = {
        "actor": actor,
        "certificate_id": certificate_id,
        "issuer_name": "Sam Scaffolder",
        "issuer_role": "supervisor",
        "receiver_name": "Rita Client",
        "receiver_role": "site_manager",
        "issued_on": date(2026, 12, 3),
    }
    kwargs.update(overrides)
    return issue_handover(db, **kwargs)  # type: ignore[arg-type]


def test_issue_snapshots_tag_and_inspection(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 3)
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]), tag_id=int(tag["id"]))
    assert draft["reference"] == "HOV-000001"
    issued = _issue(db, actor, int(draft["id"]))
    assert issued["status"] == "issued"
    assert issued["tag_kind"] == "green"
    assert issued["inspection_result"] == "pass"
    assert issued["expires_on"] == "2026-12-09"
    assert issued["derived_status"] == "issued"
    live = live_handover(db, int(hire["id"]), as_of=date(2026, 12, 5))
    assert live["live"]["reference"] == "HOV-000001"
    assert get_handover(db, int(draft["id"]), as_of=date(2026, 12, 10))["derived_status"] == (
        "expired"
    )
    assert live_handover(db, int(hire["id"]), as_of=date(2026, 12, 10))["live"] is None
    expiring = handover_expiring(db, as_of=date(2026, 12, 5), within_days=7)
    assert [row["reference"] for row in expiring] == ["HOV-000001"]
    assert len(list_handovers(db, status="issued")) == 1


def test_issue_refused_without_inspection(db: Database, actor: str, hire: dict) -> None:
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ConflictError) as caught:
        _issue(db, actor, int(draft["id"]))
    assert caught.value.code == "handover_no_inspection"


def test_issue_refused_on_failed_inspection(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        inspected_on=date(2026, 12, 2),
        result="fail",
        defects=[("missing tie", "critical")],
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ConflictError) as caught:
        _issue(db, actor, int(draft["id"]))
    assert caught.value.code == "handover_inspection_failed"


def test_issue_refused_when_overdue(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ConflictError) as caught:
        _issue(db, actor, int(draft["id"]), issued_on=date(2026, 12, 15))
    assert caught.value.code == "handover_inspection_overdue"


def test_same_signatory_and_bad_role_refused(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ValidationError) as caught:
        _issue(db, actor, int(draft["id"]), receiver_name="sam scaffolder")
    assert caught.value.code == "handover_same_signatory"
    with pytest.raises(ValidationError):
        _issue(db, actor, int(draft["id"]), issuer_role="owner")


def test_second_live_certificate_refused_and_revoke(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    first = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    _issue(db, actor, int(first["id"]))
    second = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ConflictError) as caught:
        _issue(db, actor, int(second["id"]))
    assert caught.value.code == "handover_already_issued"
    revoked = revoke_handover(
        db,
        actor=actor,
        certificate_id=int(first["id"]),
        reason="structure altered without notice",
        revoked_on=date(2026, 12, 4),
    )
    assert revoked["derived_status"] == "revoked"
    assert live_handover(db, int(hire["id"]), as_of=date(2026, 12, 5))["live"] is None
    _issue(db, actor, int(second["id"]), issued_on=date(2026, 12, 5))


def test_handover_record_document(db: Database, actor: str, hire: dict) -> None:
    from standfast.documents.core import render_text
    from standfast.documents.handover_record import handover_record_document

    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    _issue(db, actor, int(draft["id"]))
    document = handover_record_document(db, int(draft["id"]), issued_on=date(2026, 12, 3))
    assert document["kind"] == "handover_record"
    text = render_text(document)
    assert "HOV-000001" in text
    assert "Sam Scaffolder (supervisor)" in text
    assert "Rita Client (site_manager)" in text


def test_handover_summary_counts_derived_states(db: Database, actor: str, hire: dict) -> None:
    from standfast.handover import handover_summary

    assert handover_summary(db, as_of=date(2026, 12, 5))["on_hire_without_live"] == 1
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    _issue(db, actor, int(draft["id"]))
    live = handover_summary(db, as_of=date(2026, 12, 5))
    assert live["live"] == 1 and live["expired"] == 0
    assert live["on_hire_without_live"] == 0
    later = handover_summary(db, as_of=date(2026, 12, 10))
    assert later["live"] == 0 and later["expired"] == 1
    assert later["on_hire_without_live"] == 1


def test_draft_and_issue_edge_refusals(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    with pytest.raises(ValidationError) as caught:
        _issue(db, actor, int(draft["id"]), accepted_on=date(2026, 12, 2))
    assert caught.value.code == "handover_accepted_before_issue"
    with pytest.raises(Exception) as caught:
        revoke_handover(db, actor=actor, certificate_id=int(draft["id"]), reason="too soon")
    assert getattr(caught.value, "code", "") == "handover_transition_invalid"
    _issue(db, actor, int(draft["id"]))
    with pytest.raises(ValidationError) as caught:
        revoke_handover(
            db,
            actor=actor,
            certificate_id=int(draft["id"]),
            reason="backdated",
            revoked_on=date(2026, 12, 1),
        )
    assert caught.value.code == "handover_revoke_before_issue"
    with pytest.raises(ValidationError) as caught:
        handover_expiring(db, as_of=date(2026, 12, 5), within_days=-1)
    assert caught.value.code == "within_days_invalid"

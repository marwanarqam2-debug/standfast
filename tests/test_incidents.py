"""Incidents: recording, severity coherence, listing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.incidents import (
    add_corrective_action,
    cancel_corrective_action,
    complete_corrective_action,
    get_incident,
    list_corrective_actions,
    list_incidents,
    overdue_corrective_actions,
    record_incident,
    set_incident_status,
)
from standfast.store import Database
from standfast.workforce import create_crew


def _setup(db: Database, actor: str) -> dict[str, int]:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Pat Doyle", "scaffolder")])
    return {
        "site_id": int(site["id"]),
        "member_id": int(crew["members"][0]["id"]),
    }


def test_record_near_miss_and_injury(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    near = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 2),
        severity="near_miss",
        description="Coupler dropped inside exclusion zone",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 2),
        site_id=ids["site_id"],
    )
    assert near["reference"] == "INC-000001"
    assert near["status"] == "open"
    assert near["lost_time"] is False
    injury = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 3),
        severity="moderate",
        description="Sprained ankle descending ladder",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 3),
        site_id=ids["site_id"],
        injured_member_id=ids["member_id"],
        lost_time=True,
        lost_days=4,
    )
    assert injury["injured_member_name"] == "Pat Doyle"
    assert injury["lost_days"] == 4
    assert get_incident(db, int(injury["id"]))["severity"] == "moderate"


def test_incident_coherence_refusals(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    base = {
        "actor": actor,
        "occurred_on": date(2026, 2, 2),
        "description": "Something happened",
        "reported_by": "Jo Mercer",
        "reported_on": date(2026, 2, 2),
        "site_id": ids["site_id"],
    }
    with pytest.raises(ValidationError) as excinfo:
        record_incident(db, severity="near_miss", injured_name="Pat", **base)  # type: ignore[arg-type]
    assert excinfo.value.code == "incident_near_miss_incoherent"
    with pytest.raises(ValidationError) as excinfo:
        record_incident(db, severity="minor", lost_days=2, **base)  # type: ignore[arg-type]
    assert excinfo.value.code == "incident_lost_days_without_lost_time"
    with pytest.raises(ValidationError):
        record_incident(
            db,
            severity="minor",
            **{**base, "reported_on": date(2026, 2, 1)},  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        record_incident(db, severity="catastrophic", **base)  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        record_incident(db, severity="minor", injured_member_id=999, **base)  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        get_incident(db, 999)


def test_list_incidents_filters(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    for occurred, severity in [
        (date(2026, 1, 5), "near_miss"),
        (date(2026, 2, 5), "minor"),
        (date(2026, 3, 5), "minor"),
    ]:
        record_incident(
            db,
            actor=actor,
            occurred_on=occurred,
            severity=severity,
            description="Event",
            reported_by="Jo Mercer",
            reported_on=occurred,
            site_id=ids["site_id"],
        )
    assert len(list_incidents(db)) == 3
    assert len(list_incidents(db, severity="minor")) == 2
    assert len(list_incidents(db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28))) == 1
    assert list_incidents(db, status="closed") == []
    with pytest.raises(ValidationError):
        list_incidents(db, date_from=date(2026, 3, 1), date_to=date(2026, 2, 1))


def _incident(db: Database, actor: str, site_id: int) -> dict:
    return record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 2),
        severity="minor",
        description="Cut hand on coupler",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 2),
        site_id=site_id,
    )


def test_incident_lifecycle_and_close_rules(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    incident = _incident(db, actor, ids["site_id"])
    investigating = set_incident_status(
        db, actor=actor, incident_id=int(incident["id"]), status="investigating"
    )
    assert investigating["status"] == "investigating"
    with pytest.raises(ValidationError) as excinfo:
        set_incident_status(db, actor=actor, incident_id=int(incident["id"]), status="closed")
    assert excinfo.value.code == "incident_root_cause_required"
    action = add_corrective_action(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        description="Gloves briefing for all crews",
        owner="Jo Mercer",
        due_on=date(2026, 2, 9),
    )
    with pytest.raises(StateError) as excinfo:
        set_incident_status(
            db,
            actor=actor,
            incident_id=int(incident["id"]),
            status="closed",
            root_cause="Worn gloves",
        )
    assert excinfo.value.code == "incident_open_actions"
    complete_corrective_action(
        db, actor=actor, action_id=int(action["id"]), completed_on=date(2026, 2, 6)
    )
    closed = set_incident_status(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        status="closed",
        root_cause="Worn gloves; replaced and briefed",
        closed_on=date(2026, 2, 7),
    )
    assert closed["status"] == "closed"
    assert closed["root_cause"] is not None
    with pytest.raises(StateError):
        set_incident_status(
            db, actor=actor, incident_id=int(incident["id"]), status="investigating"
        )
    with pytest.raises(StateError):
        add_corrective_action(
            db,
            actor=actor,
            incident_id=int(incident["id"]),
            description="Late action",
            owner="Jo Mercer",
            due_on=date(2026, 2, 20),
        )


def test_corrective_action_overdue_report(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    incident = _incident(db, actor, ids["site_id"])
    add_corrective_action(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        description="Replace glove stock",
        owner="Jo Mercer",
        due_on=date(2026, 2, 5),
    )
    add_corrective_action(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        description="Audit glove issue",
        owner="Pat Doyle",
        due_on=date(2026, 2, 20),
    )
    done = add_corrective_action(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        description="Toolbox talk",
        owner="Jo Mercer",
        due_on=date(2026, 2, 3),
    )
    complete_corrective_action(
        db, actor=actor, action_id=int(done["id"]), completed_on=date(2026, 2, 3)
    )
    cancelled = add_corrective_action(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        description="Duplicate action",
        owner="Jo Mercer",
        due_on=date(2026, 2, 4),
    )
    cancel_corrective_action(
        db, actor=actor, action_id=int(cancelled["id"]), reason="covered by glove stock"
    )
    overdue = overdue_corrective_actions(db, as_of=date(2026, 2, 10))
    assert [(a["description"], a["days_overdue"]) for a in overdue] == [("Replace glove stock", 5)]
    mine = list_corrective_actions(db, owner="Jo Mercer", as_of=date(2026, 2, 10))
    assert len(mine) == 3
    with pytest.raises(StateError):
        complete_corrective_action(db, actor=actor, action_id=int(done["id"]))
    with pytest.raises(ValidationError):
        add_corrective_action(
            db,
            actor=actor,
            incident_id=int(incident["id"]),
            description="Backdated",
            owner="Jo Mercer",
            due_on=date(2026, 2, 1),
        )

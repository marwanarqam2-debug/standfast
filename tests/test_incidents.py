"""Incidents: recording, severity coherence, listing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, ValidationError
from standfast.incidents import get_incident, list_incidents, record_incident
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

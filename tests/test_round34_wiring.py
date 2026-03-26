"""Round-34 wiring: schema 65, export 161, doctor 91, templates 47,
KPIs 56, settings 33, document kinds 35."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_customer
from standfast.compliance_derived import sync_derived_obligations
from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import portal_grant_document
from standfast.kpi import KPI_KEYS
from standfast.migrations import MIGRATIONS
from standfast.notification_operations import (
    run_portal_grant_reminders,
    run_telematics_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.portal_access import create_grant
from standfast.settings import list_settings, set_setting
from standfast.store import Database
from standfast.workforce import create_vehicle

AS_OF = date(2026, 6, 1)


def test_round34_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 65
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 161
    for entity in (
        "portal_access_grants",
        "portal_access_log",
        "vehicle_pings",
        "design_templates",
        "design_template_uses",
    ):
        assert entity in envelope["counts"], entity
    assert "audit_log" not in envelope["counts"]
    assert len(doctor_report(db)["checks"]) == 91
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 47
    assert len(KPI_KEYS) == 56
    assert "portal_grants_expiring_30_days" in KPI_KEYS
    assert "telematics_stale_vehicles_7_days" in KPI_KEYS
    assert "design_template_uses" in KPI_KEYS
    assert len(list_settings(db)) == 33
    assert len(DOCUMENT_KINDS) == 35
    assert "portal_grant" in DOCUMENT_KINDS


def test_round34_metrics_sections(db: Database) -> None:
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["portal_access"]["grants_in_window"] == 0
    assert metrics["portal_access"]["denied"] == 0
    assert metrics["telematics"]["pings"] == 0
    assert metrics["telematics"]["stale_vehicles_7_days"] == 0
    assert metrics["design_library"]["uses"] == 0
    assert metrics["design_library"]["never_used_templates"] == 0


def _seed_grant_and_vehicle(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    grant = create_grant(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        contact_name="Jo",
        contact_email="jo@example.com",
        sections="hires",
        valid_from=date(2026, 5, 1),
        valid_to=date(2026, 6, 20),
    )
    create_vehicle(db, actor=actor, registration="AB12 CDE", capacity_kg=1000)
    return int(grant["id"])


def test_round34_reminders_and_compliance(db: Database, actor: str) -> None:
    _seed_grant_and_vehicle(db, actor)
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    queued = run_portal_grant_reminders(db, actor=actor, as_of=AS_OF)
    assert queued["queued"] == 1
    again = run_portal_grant_reminders(db, actor=actor, as_of=AS_OF)
    assert again["queued"] == 0
    stale = run_telematics_reminders(db, actor=actor, as_of=AS_OF)
    assert stale["queued"] == 1
    synced = sync_derived_obligations(db, actor=actor, owner="ops")
    assert synced["created"] >= 1
    resynced = sync_derived_obligations(db, actor=actor, owner="ops")
    assert resynced["created"] == 0


def test_portal_grant_document(db: Database, actor: str) -> None:
    grant_id = _seed_grant_and_vehicle(db, actor)
    document = portal_grant_document(db, grant_id, issued_on=AS_OF)
    assert document["kind"] == "portal_grant"
    text = render_document(document, format="text")
    assert "jo@example.com" in text
    assert "record-only" in text

"""Round-25 wiring: export, doctor, metrics, notifications, API."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component, create_customer
from standfast.checklists import install_standard_template
from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.notification_operations import (
    run_checklist_reminders,
    run_portal_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.optimisation import run_optimisation
from standfast.portal_packs import create_pack, generate_pack
from standfast.settings import set_setting
from standfast.store import Database

DAY = date(2026, 12, 20)


def seed(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    customer = create_customer(db, actor=actor, name="Acme")
    run_optimisation(db, actor=actor, as_of=date(2026, 3, 2))
    install_standard_template(db, actor=actor)
    pack = create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Monthly",
        sections="hires,balance",
        cadence="monthly",
        first_due_on=date(2026, 12, 1),
    )
    generate_pack(db, actor=actor, pack_id=int(pack["id"]), generated_on=DAY)


def test_export_includes_round25(db: Database, actor: str) -> None:
    seed(db, actor)
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert envelope["counts"]["optimisation_runs"] == 1
    assert envelope["counts"]["optimisation_lines"] >= 1
    assert envelope["counts"]["checklist_templates"] == 1
    assert envelope["counts"]["checklist_items"] == 10
    assert envelope["counts"]["portal_packs"] == 1
    assert envelope["counts"]["portal_pack_generations"] == 1
    pack = envelope["entities"]["portal_packs"][0]
    assert pack["generations"][0]["manifest_sha256"]
    # The audit trail is never exported: two exports are identical
    # apart from the envelope timestamp.
    again = export_json(db, actor=actor)
    assert again["entities"] == envelope["entities"]
    assert "audit_log" not in envelope["counts"]


def test_doctor_round25_checks(db: Database, actor: str) -> None:
    seed(db, actor)
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    codes = {check["name"] for check in report["checks"]}
    assert {
        "optimisation_line_arithmetic",
        "checklist_completion_links",
        "portal_generation_manifests",
    } <= codes
    failing = [check for check in report["checks"] if check["status"] != "ok"]
    assert failing == []


def test_metrics_round25_sections(db: Database, actor: str) -> None:
    seed(db, actor)
    metrics = collect_metrics(db, as_of=DAY)
    assert metrics["optimisation"]["draft_runs"] == 1
    assert metrics["checklists"]["active_templates"] == 1
    assert metrics["portal"]["active_packs"] == 1
    assert metrics["portal"]["generated_last_30_days"] == 1


def test_notifications_round25(db: Database, actor: str) -> None:
    seed(db, actor)
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 58
    # No company email: due packs count as skipped, never queued.
    result = run_portal_reminders(db, actor=actor, as_of=date(2027, 1, 2))
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 1
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    result = run_portal_reminders(db, actor=actor, as_of=date(2027, 1, 2))
    assert result["queued"] == 1
    again = run_portal_reminders(db, actor=actor, as_of=date(2027, 1, 2))
    assert again["queued"] == 0
    assert again["already_queued"] == 1
    stale = run_checklist_reminders(db, actor=actor, as_of=DAY)
    assert stale["queued"] == 0


def test_api_round25_methods(db: Database, actor: str) -> None:
    seed(db, actor)
    status, envelope = rpc(db, "optimisation.list")
    assert status == 200 and len(envelope["result"]) == 1
    status, envelope = rpc(db, "optimisation.summary", {"id": 1})
    assert status == 200 and envelope["result"]["components"] >= 1
    status, envelope = rpc(db, "checklist.templates")
    assert status == 200 and envelope["result"][0]["code"] == "STANDARD"
    status, envelope = rpc(db, "checklist.trend")
    assert status == 200
    status, envelope = rpc(db, "portal.list")
    assert status == 200 and len(envelope["result"]) == 1
    status, envelope = rpc(db, "portal.due", {"as_of": "2027-01-02"})
    assert status == 200 and len(envelope["result"]) == 1
    status, envelope = rpc(db, "portal.generate", {"id": 1})
    assert status == 400  # generated_on required, never defaulted

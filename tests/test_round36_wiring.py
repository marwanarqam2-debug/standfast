"""Round-36 wiring: schema 68, export 168, doctor 94, templates 51,
KPIs 59, document kinds 38."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc
from tests.test_dismantle import make_plan, seed_hire
from tests.test_experiments import make_experiment

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_customer
from standfast.data_export import export_json
from standfast.dismantle import add_step
from standfast.dismantle_lifecycle import activate_plan
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.experiment import dismantle_plan_document, experiment_document
from standfast.experiment_lifecycle import start_experiment
from standfast.experiments import assign_customer
from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.migrations import MIGRATIONS
from standfast.notification_experiments import run_dismantle_reminders, run_experiment_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database


def test_round36_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 72
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    for entity in (
        "pricing_experiments",
        "pricing_experiment_assignments",
        "pricing_experiment_outcomes",
        "dismantle_plans",
        "dismantle_steps",
        "dismantle_recovery_lines",
    ):
        assert entity in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
    checks = doctor_report(db)["checks"]
    assert len(checks) == 101
    names = {check["name"] for check in checks}
    assert "experiment_assignment_coherence" in names
    assert "dismantle_recovery_coherence" in names
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 55
    assert len(KPI_KEYS) == 66
    assert "experiments_due_for_conclusion" in KPI_KEYS
    assert "dismantle_plans_overdue" in KPI_KEYS
    assert len(DOCUMENT_KINDS) == 40
    assert "pricing_experiment" in DOCUMENT_KINDS
    assert "dismantle_plan" in DOCUMENT_KINDS


def test_round36_metrics_kpi_documents_and_reminders(db: Database, actor: str) -> None:
    experiment = make_experiment(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    assign_customer(
        db,
        actor=actor,
        experiment_id=int(experiment["id"]),
        customer_id=int(customer["id"]),
        assigned_on=date(2027, 1, 1),
    )
    start_experiment(
        db, actor=actor, experiment_id=int(experiment["id"]), started_on=date(2027, 1, 1)
    )

    hire_id = seed_hire(db, actor)
    plan = make_plan(db, actor, hire_id)
    add_step(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        title="Strike everything",
        kind="other",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 13),
        weight_bp=10000,
    )
    activate_plan(db, actor=actor, plan_id=int(plan["id"]))

    as_of = date(2027, 4, 15)
    metrics = collect_metrics(db, as_of=as_of)
    assert metrics["experiments"]["by_status"]["running"] == 1
    assert metrics["experiments"]["due_for_conclusion"] == 1
    assert metrics["experiments"]["assignments"] == 1
    assert metrics["dismantle"]["by_status"]["active"] == 1
    assert metrics["dismantle"]["overdue_active"] == 1
    assert metrics["dismantle"]["issued_quantity"] == 60
    snapshot = capture_snapshot(db, actor=actor, as_of=as_of)
    assert snapshot["values"]["experiments_due_for_conclusion"]["value"] == 1
    assert snapshot["values"]["dismantle_plans_overdue"]["value"] == 1

    document = experiment_document(db, int(experiment["id"]), issued_on=as_of)
    assert document["kind"] == "pricing_experiment"
    text = render_document(document, format="text")
    assert "Assignment rule" in text
    assert "repriced nobody" in text
    plan_document = dismantle_plan_document(db, int(plan["id"]), issued_on=as_of)
    assert plan_document["kind"] == "dismantle_plan"
    plan_text = render_document(plan_document, format="text")
    assert "Strike sequence" in plan_text
    assert "Component recovery" in plan_text

    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    queued = run_experiment_reminders(db, actor=actor, as_of=as_of)
    assert queued["queued"] == 1
    assert run_experiment_reminders(db, actor=actor, as_of=as_of)["queued"] == 0
    queued = run_dismantle_reminders(db, actor=actor, as_of=as_of)
    assert queued["queued"] == 1
    assert run_dismantle_reminders(db, actor=actor, as_of=as_of)["queued"] == 0


def test_experiment_and_dismantle_api(db: Database, actor: str) -> None:
    experiment = make_experiment(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    status, envelope = rpc(
        db,
        "experiment.assign",
        {"experiment_id": int(experiment["id"]), "customer_id": int(customer["id"])},
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "experiment.start", {"experiment_id": int(experiment["id"])})
    assert status == 200, envelope
    status, envelope = rpc(db, "experiment.summary", {"as_of": "2027-02-01"})
    assert status == 200, envelope
    assert envelope["result"]["counts"]["running"] == 1

    hire_id = seed_hire(db, actor)
    status, envelope = rpc(
        db,
        "dismantle.create",
        {
            "hire_id": hire_id,
            "name": "Strike north elevation",
            "planned_start": "2026-02-02",
            "planned_end": "2026-02-13",
        },
    )
    assert status == 200, envelope
    assert envelope["result"]["recovery"]["issued_quantity"] == 60
    status, envelope = rpc(db, "dismantle.summary", {"as_of": "2026-02-10"})
    assert status == 200, envelope
    assert envelope["result"]["counts"]["draft"] == 1

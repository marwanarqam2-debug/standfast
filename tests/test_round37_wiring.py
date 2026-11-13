"""Round-37 wiring: schema 70, export 171, doctor 96, templates 53,
KPIs 61, document kinds 39."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc
from tests.test_renewals import open_case, quote

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_customer
from standfast.customer_health import snapshot_customer_health
from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.renewal import renewal_case_document
from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.migrations import MIGRATIONS
from standfast.notification_renewals import run_health_reminders, run_renewal_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.renewals import accept_renewal_quote
from standfast.settings import set_setting
from standfast.store import Database


def test_round37_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 72
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    for entity in (
        "insurance_renewal_cases",
        "insurance_renewal_quotes",
        "customer_health_snapshots",
    ):
        assert entity in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
    checks = doctor_report(db)["checks"]
    assert len(checks) == 101
    names = {check["name"] for check in checks}
    assert "renewal_case_coherence" in names
    assert "customer_health_coherence" in names
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 58
    assert len(KPI_KEYS) == 66
    assert "renewal_cases_overdue" in KPI_KEYS
    assert "customers_health_watch" in KPI_KEYS
    assert len(DOCUMENT_KINDS) == 41
    assert "renewal_case" in DOCUMENT_KINDS


def test_round37_metrics_kpi_document_and_reminders(db: Database, actor: str) -> None:
    case = open_case(db)
    quote(db, int(case["id"]))
    customer = create_customer(db, actor=actor, name="Watch Co")
    as_of = date(2027, 1, 15)
    snapshot_customer_health(db, actor=actor, customer_id=int(customer["id"]), as_of=as_of)

    metrics = collect_metrics(db, as_of=as_of)
    assert metrics["renewals"]["by_status"]["open"] == 1
    assert metrics["renewals"]["overdue_open"] == 1
    assert metrics["renewals"]["quotes"] == 1
    assert metrics["customer_health"]["snapshots"] == 1
    assert metrics["customer_health"]["latest_watch_or_worse"] == 1
    snapshot = capture_snapshot(db, actor=actor, as_of=as_of)
    assert snapshot["values"]["renewal_cases_overdue"]["value"] == 1
    assert snapshot["values"]["customers_health_watch"]["value"] == 1

    document = renewal_case_document(db, int(case["id"]), issued_on=as_of)
    assert document["kind"] == "renewal_case"
    text = render_document(document, format="text")
    assert "Quotes recorded" in text
    assert "Beta Insurance" in text

    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    queued = run_renewal_reminders(db, actor=actor, as_of=as_of)
    assert queued["queued"] == 1
    assert run_renewal_reminders(db, actor=actor, as_of=as_of)["queued"] == 0
    queued = run_health_reminders(db, actor=actor, as_of=as_of)
    assert queued["queued"] == 1
    assert run_health_reminders(db, actor=actor, as_of=as_of)["queued"] == 0


def test_renewal_and_health_api(db: Database, actor: str) -> None:
    case = open_case(db)
    offered = quote(db, int(case["id"]))
    status, envelope = rpc(db, "renewal.compare", {"id": int(case["id"])})
    assert status == 200, envelope
    assert envelope["result"]["quotes"][0]["premium_delta_cents"] == 5_000
    accepted = accept_renewal_quote(
        db,
        actor="jo",
        case_id=int(case["id"]),
        quote_id=int(offered["id"]),
        decided_on=date(2026, 12, 1),
    )
    assert accepted["status"] == "accepted"
    status, envelope = rpc(db, "renewal.summary", {"as_of": "2027-01-15"})
    assert status == 200, envelope
    assert envelope["result"]["cases"]["accepted"] == 1

    customer = create_customer(db, actor=actor, name="Api Co")
    status, envelope = rpc(db, "health.score", {"id": int(customer["id"]), "as_of": "2027-01-15"})
    assert status == 200, envelope
    assert envelope["result"]["band"] in {"watch", "at_risk", "stable", "strong"}
    status, envelope = rpc(db, "health.watchlist", {"as_of": "2027-01-15"})
    assert status == 200, envelope

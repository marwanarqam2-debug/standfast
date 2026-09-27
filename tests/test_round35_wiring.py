"""Round-35 wiring: schema 66, export 162, doctor 92, templates 49,
KPIs 57, document kinds 36."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.analytics.metrics import collect_metrics
from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.extension import extension_request_document
from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.migrations import MIGRATIONS
from standfast.notification_extensions import run_extension_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database
from test_extensions import ask, seed

AS_OF = date(2026, 1, 12)


def test_round35_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 72
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert "hire_extension_requests" in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
    checks = doctor_report(db)["checks"]
    assert len(checks) == 101
    assert "extension_request_coherence" in {check["name"] for check in checks}
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 55
    assert len(KPI_KEYS) == 66
    assert "extension_requests_pending" in KPI_KEYS
    assert len(DOCUMENT_KINDS) == 40
    assert "extension_request" in DOCUMENT_KINDS


def test_round35_metrics_kpi_document_and_reminders(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id, expires_on=date(2026, 1, 20))
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["extensions"]["by_status"]["pending"] == 1
    assert metrics["extensions"]["pending_charge_cents"] == 20_000
    assert metrics["extensions"]["expired_pending"] == 0
    snapshot = capture_snapshot(db, actor=actor, as_of=AS_OF)
    assert snapshot["values"]["extension_requests_pending"]["value"] == 1

    document = extension_request_document(db, int(request["id"]), issued_on=AS_OF)
    assert document["kind"] == "extension_request"
    text = render_document(document, format="text")
    assert "EXT-000001" in text
    assert "Snapshotted hire line rates" in text
    assert "Re-resolved current price lists" in text

    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    queued = run_extension_reminders(db, actor=actor, as_of=AS_OF)
    assert queued["queued"] == 1
    again = run_extension_reminders(db, actor=actor, as_of=AS_OF)
    assert again["queued"] == 0
    expired = run_extension_reminders(db, actor=actor, as_of=date(2026, 1, 21))
    assert expired["queued"] == 1


def test_extension_api(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    status, envelope = rpc(
        db,
        "extension.create",
        {
            "hire_id": hire_id,
            "requested_by": "Jo at Acme",
            "requested_on": "2026-01-12",
            "requested_end": "2026-02-02",
            "reason": "brickwork overran",
        },
    )
    assert status == 200, envelope
    request_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "extension.approve",
        {"id": request_id, "decided_on": "2026-01-13"},
        actor="lee",
    )
    assert status == 200, envelope
    status, envelope = rpc(
        db,
        "extension.apply",
        {"id": request_id, "applied_on": "2026-01-14"},
        actor="lee",
    )
    assert status == 200, envelope
    assert envelope["result"]["status"] == "applied"
    status, envelope = rpc(db, "extension.summary", {"as_of": "2026-01-15"})
    assert status == 200, envelope
    assert envelope["result"]["applied_charge_cents"] == 20_000

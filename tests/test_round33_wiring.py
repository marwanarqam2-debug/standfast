"""Round-33 wiring: schema 62, export 156, doctor 88, templates 45,
KPIs 53, settings 33, document kinds 34."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS
from standfast.kpi import KPI_KEYS
from standfast.migrations import MIGRATIONS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import list_settings
from standfast.store import Database


def test_round33_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 72
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert "competency_requirements" in envelope["counts"]
    assert "competency_assessments" in envelope["counts"]
    assert "yard_audits" in envelope["counts"]
    assert "yard_audit_items" in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
    assert len(doctor_report(db)["checks"]) == 101
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 55
    assert len(KPI_KEYS) == 63
    assert "competency_assessments_expiring_90_days" in KPI_KEYS
    assert "yard_audit_actions_overdue" in KPI_KEYS
    assert len(list_settings(db)) == 36
    assert len(DOCUMENT_KINDS) == 40


def test_round33_metrics_sections(db: Database) -> None:
    metrics = collect_metrics(db, as_of=date(2026, 6, 1))
    assert metrics["competency"]["requirements"] == 0
    assert metrics["competency"]["draft_sessions"] == 0
    assert metrics["yard_audits"]["total"] == 0
    assert metrics["yard_audits"]["open_actions"] == 0
    assert metrics["yard_audits"]["overdue_actions"] == 0

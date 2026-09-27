"""Round-29 wiring: counts across export, doctor, templates, KPIs."""

from __future__ import annotations

from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS
from standfast.kpi import KPI_KEYS
from standfast.migrations import MIGRATIONS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.store import Database


def test_round29_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 72
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert "audit_log" not in envelope["counts"]
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 55
    assert len(KPI_KEYS) == 66
    assert len(DOCUMENT_KINDS) == 40

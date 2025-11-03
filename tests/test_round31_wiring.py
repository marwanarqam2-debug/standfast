"""Round-31 wiring: schema 59, export 151, doctor 84, templates 42,
KPIs 49, settings 32, document kinds 27."""

from __future__ import annotations

from standfast.data_export import export_json
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS
from standfast.kpi import KPI_KEYS
from standfast.migrations import MIGRATIONS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import list_settings
from standfast.store import Database


def test_round31_counts(db: Database, actor: str) -> None:
    assert MIGRATIONS[-1][0] == 59
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 151
    assert "audit_log" not in envelope["counts"]
    assert len(doctor_report(db)["checks"]) == 84
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 42
    assert len(KPI_KEYS) == 49
    assert len(list_settings(db)) == 32
    assert len(DOCUMENT_KINDS) == 28

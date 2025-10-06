"""Round-30 wiring: investigations present across every surface."""

from __future__ import annotations

from standfast.data_export import export_json
from standfast.documents.core import DOCUMENT_KINDS
from standfast.kpi import KPI_KEYS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.store import Database


def test_investigations_wired_everywhere(db: Database, actor: str) -> None:
    envelope = export_json(db, actor=actor)
    for entity in (
        "incident_investigations",
        "investigation_evidence",
        "investigation_recommendations",
    ):
        assert entity in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
    install_default_templates(db, actor=actor)
    codes = {row["code"] for row in list_templates(db)}
    assert {"investigation_overdue", "recommendation_undecided"} <= codes
    assert {"overdue_investigations", "investigation_signoff_rate_bp"} <= set(KPI_KEYS)
    assert "investigation" in DOCUMENT_KINDS

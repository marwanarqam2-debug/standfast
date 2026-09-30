"""Round 38 wiring: counts and registries agree."""

from __future__ import annotations

from standfast.api_methods import METHODS
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS
from standfast.export_registry import EXPORT_ENTITIES
from standfast.kpi import KPI_KEYS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.store import Database


def test_round38_counts(db: Database, actor: str) -> None:
    assert db.initialise() == 72
    assert len(EXPORT_ENTITIES) == 180
    assert "handover_certificates" in EXPORT_ENTITIES
    assert "supplier_review_cases" in EXPORT_ENTITIES
    assert "audit_log" not in EXPORT_ENTITIES
    assert len(DOCUMENT_KINDS) == 40
    assert len(KPI_KEYS) == 66
    assert len(METHODS) == 328
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 58
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    names = {check["name"] for check in report["checks"]}
    assert {"handover_coherence", "supplier_review_coherence"} <= names

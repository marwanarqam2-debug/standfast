"""Round 39 wiring: counts and registries agree."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.api_methods import METHODS
from standfast.doctor import doctor_report
from standfast.documents.core import DOCUMENT_KINDS
from standfast.export_registry import EXPORT_ENTITIES
from standfast.kpi import KPI_KEYS
from standfast.migrations import MIGRATIONS
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import list_settings
from standfast.store import Database


def test_round39_counts(db: Database, actor: str) -> None:
    assert db.initialise() == 72
    assert MIGRATIONS[-1][0] == 72
    assert len(EXPORT_ENTITIES) == 180
    for entity in (
        "welfare_checks",
        "welfare_actions",
        "near_miss_log",
        "design_checks",
        "design_check_findings",
        "slotting_plans",
        "slotting_plan_lines",
    ):
        assert entity in EXPORT_ENTITIES
    assert "audit_log" not in EXPORT_ENTITIES
    assert len(DOCUMENT_KINDS) == 41
    assert "design_check_signoff" in DOCUMENT_KINDS
    assert len(KPI_KEYS) == 66
    assert {
        "welfare_open_high_band",
        "design_checks_open_over_14_days",
        "slotting_draft_lines",
    } <= set(KPI_KEYS)
    assert len(METHODS) == 356
    assert {
        "welfare.check",
        "near_miss.log",
        "design_check.decide",
        "slotting.apply",
    } <= set(METHODS)
    assert len(list_settings(db)) == 36
    install_default_templates(db, actor=actor)
    templates = list_templates(db)
    assert len(templates) == 58
    codes = {str(template["code"]) for template in templates}
    assert {"welfare_high_band", "design_check_stale", "near_miss_serious_open"} <= codes
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    assert report["problems"] == 0
    names = {check["name"] for check in report["checks"]}
    assert {
        "welfare_segregation_coherent",
        "design_check_independence_coherent",
        "slotting_applied_coherent",
    } <= names
    metrics = collect_metrics(db, as_of=date(2026, 12, 27))
    assert metrics["welfare"]["open_high_band"] == 0
    assert metrics["design_checks"]["open_over_14_days"] == 0
    assert metrics["slotting"]["draft_lines"] == 0

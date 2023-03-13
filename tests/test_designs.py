"""Saved designs: save, revise, finalise, compare, traceability."""

from __future__ import annotations

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.designs import (
    compare_designs,
    design_traceability,
    finalise_design,
    get_design,
    list_designs,
    revise_design,
    save_design,
)
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database

BIRDCAGE = {"length_m": "6", "width_m": "4", "height_m": "6"}


def test_save_and_get_design(db: Database, actor: str) -> None:
    saved = save_design(db, actor=actor, name="Atrium birdcage", kind="birdcage", spec=BIRDCAGE)
    assert saved["reference"] == f"DS-{saved['id']:06d}"
    assert saved["status"] == "draft"
    assert saved["revision"] == 1
    assert saved["spec"] == BIRDCAGE
    assert saved["result"]["kind"] == "birdcage"
    assert get_design(db, saved["id"])["name"] == "Atrium birdcage"
    assert [row["id"] for row in list_designs(db, kind="birdcage")] == [saved["id"]]
    assert list_designs(db, status="final") == []


def test_revise_supersedes_and_keeps_history(db: Database, actor: str) -> None:
    first = save_design(db, actor=actor, name="Tower", kind="stair_tower", spec={"height_m": "6"})
    second = revise_design(db, actor=actor, design_id=first["id"], spec={"height_m": "8"})
    assert second["revision"] == 2
    assert second["parent_design_id"] == first["id"]
    assert get_design(db, first["id"])["status"] == "superseded"
    with pytest.raises(ValidationError) as excinfo:
        revise_design(db, actor=actor, design_id=first["id"], spec={"height_m": "10"})
    assert excinfo.value.code == "design_not_draft"


def test_finalise_locks_design(db: Database, actor: str) -> None:
    saved = save_design(
        db,
        actor=actor,
        name="Bay",
        kind="loading_bay",
        spec={"width_m": "4", "depth_m": "2", "height_m": "6"},
    )
    final = finalise_design(db, actor=actor, design_id=saved["id"])
    assert final["status"] == "final"
    assert final["finalised_by"] == actor
    with pytest.raises(ValidationError):
        finalise_design(db, actor=actor, design_id=saved["id"])


def test_compare_designs_diffs_items_and_totals(db: Database, actor: str) -> None:
    small = save_design(db, actor=actor, name="Small", kind="birdcage", spec=BIRDCAGE)
    big = save_design(
        db,
        actor=actor,
        name="Big",
        kind="birdcage",
        spec={"length_m": "8", "width_m": "4", "height_m": "6"},
    )
    diff = compare_designs(db, small["id"], big["id"])
    assert diff["same_kind"] is True
    standards = next(row for row in diff["item_differences"] if row["key"] == "standards")
    assert standards["difference"] == standards["right_quantity"] - standards["left_quantity"] > 0
    assert diff["totals"]["total_components"]["difference"] > 0


def test_design_links_and_traceability(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    site = create_site(db, actor=actor, customer_id=customer["id"], name="Depot")
    saved = save_design(
        db,
        actor=actor,
        name="Facade",
        kind="facade",
        spec={"facade_length_m": "10", "height_m": "6"},
        customer_id=customer["id"],
        site_id=site["id"],
    )
    trace = design_traceability(db, saved["id"])
    assert trace["design"]["reference"] == saved["reference"]
    assert trace["quotes"] == [] and trace["hires"] == []
    other = create_customer(db, actor=actor, name="Other")
    with pytest.raises(ValidationError) as excinfo:
        save_design(
            db,
            actor=actor,
            name="Bad",
            kind="facade",
            spec={"facade_length_m": "10", "height_m": "6"},
            customer_id=other["id"],
            site_id=site["id"],
        )
    assert excinfo.value.code == "design_site_customer_mismatch"
    with pytest.raises(NotFoundError):
        get_design(db, 9999)


def test_metrics_designs_section(db: Database, actor: str) -> None:
    from standfast.analytics.metrics import collect_metrics

    save_design(db, actor=actor, name="Atrium", kind="birdcage", spec=BIRDCAGE)
    metrics = collect_metrics(db)
    assert metrics["designs"]["by_status"]["draft"] == 1
    assert metrics["designs"]["by_kind"] == {"birdcage": 1}
    assert metrics["designs"]["quoted"] == 0

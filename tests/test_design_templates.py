"""Design library: templates from finalised designs, traced uses."""

from __future__ import annotations

import pytest

from standfast.design_templates import (
    archive_template,
    create_template,
    get_template,
    instantiate_template,
    list_templates,
    merge_overrides,
    template_usage,
)
from standfast.designs import finalise_design, save_design
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database

BIRDCAGE = {"length_m": "6", "width_m": "4", "height_m": "6", "load_class_name": "light"}


@pytest.fixture
def template(db: Database, actor: str) -> dict:
    design = save_design(db, actor=actor, name="Atrium", kind="birdcage", spec=BIRDCAGE)
    finalise_design(db, actor=actor, design_id=design["id"])
    return create_template(db, actor=actor, design_id=design["id"], name="Standard birdcage")


def test_template_requires_finalised_source(db: Database, actor: str) -> None:
    draft = save_design(db, actor=actor, name="Draft", kind="birdcage", spec=BIRDCAGE)
    with pytest.raises(ValidationError) as raised:
        create_template(db, actor=actor, design_id=draft["id"], name="Nope")
    assert raised.value.code == "design_template_source_not_final"


def test_template_create_list_and_duplicate_name(db: Database, actor: str, template: dict) -> None:
    assert template["reference"].startswith("DTPL-")
    assert template["spec"] == BIRDCAGE
    assert [row["id"] for row in list_templates(db, kind="birdcage")] == [template["id"]]
    with pytest.raises(ConflictError):
        create_template(
            db, actor=actor, design_id=template["source_design_id"], name="Standard birdcage"
        )


def test_merge_overrides_rules() -> None:
    merged = merge_overrides("birdcage", dict(BIRDCAGE), {"height_m": "8", "load_class_name": None})
    assert merged["height_m"] == "8" and "load_class_name" not in merged
    with pytest.raises(ValidationError):
        merge_overrides("birdcage", dict(BIRDCAGE), {"surprise": "1"})
    with pytest.raises(ValidationError):
        merge_overrides("birdcage", dict(BIRDCAGE), {"height_m": None})


def test_instantiate_recomputes_and_traces_use(db: Database, actor: str, template: dict) -> None:
    result = instantiate_template(
        db,
        actor=actor,
        template_id=template["id"],
        name="Taller atrium",
        overrides={"height_m": "9"},
    )
    design = result["design"]
    assert design["status"] == "draft" and design["spec"]["height_m"] == "9"
    assert design["result"]["kind"] == "birdcage"
    shown = get_template(db, template["id"])
    assert shown["use_count"] == 1
    assert shown["uses"][0]["overrides"] == {"height_m": "9"}
    assert shown["uses"][0]["design_reference"] == design["reference"]
    # The template spec itself never moved.
    assert shown["spec"] == BIRDCAGE
    with pytest.raises(ValidationError):
        instantiate_template(
            db,
            actor=actor,
            template_id=template["id"],
            name="Bad",
            overrides={"height_m": "not-a-number"},
        )
    assert get_template(db, template["id"])["use_count"] == 1


def test_archive_blocks_instantiation_and_usage(db: Database, actor: str, template: dict) -> None:
    other_design = save_design(
        db, actor=actor, name="Stair", kind="stair_tower", spec={"height_m": "6"}
    )
    finalise_design(db, actor=actor, design_id=other_design["id"])
    unused = create_template(db, actor=actor, design_id=other_design["id"], name="Stair std")
    instantiate_template(db, actor=actor, template_id=template["id"], name="Copy")
    usage = template_usage(db)
    assert usage["template_count"] == 2 and usage["total_uses"] == 1
    assert usage["never_used"] == [unused["reference"]]
    assert {row["kind"]: row["uses"] for row in usage["by_kind"]} == {
        "birdcage": 1,
        "stair_tower": 0,
    }
    archived = archive_template(db, actor=actor, template_id=template["id"])
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        instantiate_template(db, actor=actor, template_id=template["id"], name="Late")
    with pytest.raises(StateError):
        archive_template(db, actor=actor, template_id=template["id"])

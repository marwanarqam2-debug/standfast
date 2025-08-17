"""bind_service: registry declarations inferred from signatures."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.api_params import Params, bind_service
from standfast.store import Database


def _read(db: Database, record_id: int, *, status: str | None = None, limit: int = 10) -> dict:
    return {"id": record_id, "status": status, "limit": limit}


def _write(
    db: Database,
    *,
    actor: str,
    title: str,
    due_on: date,
    note: str | None = None,
    urgent: bool = False,
    internal: str = "x",
) -> dict:
    return {
        "actor": actor,
        "title": title,
        "due_on": due_on.isoformat(),
        "note": note,
        "urgent": urgent,
        "internal": internal,
    }


def test_inferred_read_method(db: Database) -> None:
    handler, mutating, allowed, _summary = bind_service(_read, "read one")
    assert mutating is False
    assert allowed == ("record_id", "status", "limit")
    result = handler(db, Params({"record_id": 7}, allowed), "sam")
    assert result == {"id": 7, "status": None, "limit": 10}


def test_inferred_mutating_method_with_exclude(db: Database) -> None:
    handler, mutating, allowed, _summary = bind_service(_write, "write one", exclude=("internal",))
    assert mutating is True
    assert allowed == ("title", "due_on", "note", "urgent")
    result = handler(
        db,
        Params({"title": "T", "due_on": "2026-12-26", "urgent": True}, allowed),
        "sam",
    )
    assert result["actor"] == "sam"
    assert result["urgent"] is True
    assert result["internal"] == "x"


def test_rename_exposes_public_name(db: Database) -> None:
    handler, _mutating, allowed, _summary = bind_service(
        _read, "read one", rename={"record_id": "id"}
    )
    assert allowed[0] == "id"
    assert handler(db, Params({"id": 3}, allowed), "sam")["id"] == 3


def test_unannotated_param_refused() -> None:
    def bad(db: Database, mystery) -> None:  # type: ignore[no-untyped-def]
        return None

    with pytest.raises(AssertionError, match="unannotated"):
        bind_service(bad, "bad")


def test_exotic_type_refused() -> None:
    def bad(db: Database, *, ratio: float) -> None:
        return None

    with pytest.raises(AssertionError, match="cannot infer"):
        bind_service(bad, "bad")


def test_optional_bool_none_inference(db: Database) -> None:
    def maybe(db: Database, *, flag: bool | None = None) -> dict:
        return {"flag": flag}

    handler, _mutating, allowed, _summary = bind_service(maybe, "maybe")
    assert handler(db, Params({}, allowed), "sam") == {"flag": None}
    assert handler(db, Params({"flag": False}, allowed), "sam") == {"flag": False}

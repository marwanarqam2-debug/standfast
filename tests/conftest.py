from __future__ import annotations

import pytest

from standfast.store import Database


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(tmp_path / "yard.db")
    database.initialise()
    return database


@pytest.fixture
def actor() -> str:
    return "sam"

"""Shared fixtures: one migrated template database, copied per test.

Every test used to pay for all schema migrations from scratch (22 and
counting) plus its own copy of the CLI runner fixture -- two dozen
identical ``cli`` fixtures across the CLI test modules. The template
is built once per session, checkpointed out of WAL, and copied: a
test still gets a pristine, isolated database file, it just does not
replay history to get one. Seeded variants (analytics, documents,
commands) keep their local fixtures on purpose.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from standfast.cli import main
from standfast.store import Database

CliRunner = Callable[..., tuple[int, str, str]]


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("template") / "yard.db"
    Database(path).initialise()
    # Fold the WAL back into the main file so a plain copy is complete.
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return path


@pytest.fixture
def db(tmp_path: Path, template_db: Path) -> Database:
    path = tmp_path / "yard.db"
    shutil.copyfile(template_db, path)
    return Database(path)


@pytest.fixture
def actor() -> str:
    return "sam"


@pytest.fixture
def cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> CliRunner:
    """Run the real CLI entry point against a not-yet-created database.

    The path deliberately does not exist: tests assert the
    missing-database exit code and drive ``init`` themselves, so this
    fixture must not pre-create anything.
    """
    db_path = tmp_path / "yard.db"

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False) -> tuple[int, str, str]:
        args = ["--db", str(db_path)]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run

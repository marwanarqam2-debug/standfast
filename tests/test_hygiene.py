"""The tracked tree must never contain internal notes or private files."""

from __future__ import annotations

import subprocess
from pathlib import Path

FORBIDDEN_NAMES = {"STATE.md", "TODO.md", "PLAN.md", "NOTES.md", "SCRATCH.md", ".env"}
FORBIDDEN_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".log", ".swp", ".swo")


def tracked_files() -> list[str]:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line]


def test_tracked_tree_has_no_internal_or_private_files() -> None:
    offenders = [
        path
        for path in tracked_files()
        if Path(path).name in FORBIDDEN_NAMES or path.endswith(FORBIDDEN_SUFFIXES)
    ]
    assert offenders == []

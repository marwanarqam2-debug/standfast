from __future__ import annotations

import hashlib
import json
import sqlite3
import stat

import pytest

from standfast.backup import create_backup
from standfast.catalogue import create_customer
from standfast.errors import ValidationError
from standfast.reports import audit_trail


def test_create_backup_manifest_permissions_and_contents(db, actor, tmp_path) -> None:
    create_customer(db, actor=actor, name="Acme")
    out = tmp_path / "backups"
    result = create_backup(db, actor=actor, output_dir=out)
    backup = tmp_path / "backups" / result["path"].split("/")[-1]
    assert backup.exists()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    manifest = json.loads((tmp_path / "backups" / (backup.name + ".manifest.json")).read_text())
    assert (
        stat.S_IMODE((tmp_path / "backups" / (backup.name + ".manifest.json")).stat().st_mode)
        == 0o600
    )
    assert manifest["format"] == "standfast-backup"
    assert manifest["schema_version"] == result["schema_version"]
    assert manifest["row_counts"]["customers"] == 1
    assert manifest["bytes"] == backup.stat().st_size
    assert manifest["sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    conn = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
    try:
        assert conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # The backup's own audit row is in the source, not the copy.
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_log")]
        assert "data.backup_create" not in actions
    finally:
        conn.close()
    assert audit_trail(db, entity_type="backup")[0]["action"] == "data.backup_create"


def test_create_backup_same_second_gets_suffix(db, actor, tmp_path) -> None:
    first = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    second = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    assert first["path"] != second["path"]
    assert second["path"].endswith("-2.db")


def test_create_backup_requires_actor(db, tmp_path) -> None:
    with pytest.raises(ValidationError):
        create_backup(db, actor=" ", output_dir=tmp_path)
    assert not list(tmp_path.glob("standfast-backup-*"))

from __future__ import annotations

import hashlib
import json
import sqlite3
import stat

import pytest

from standfast.backup import create_backup, verify_backup
from standfast.catalogue import create_customer
from standfast.errors import NotFoundError, ValidationError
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


def test_verify_backup_ok_and_missing(db, actor, tmp_path) -> None:
    create_customer(db, actor=actor, name="Acme")
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    report = verify_backup(result["path"])
    assert report["status"] == "ok"
    assert report["exit_code"] == 0
    assert report["integrity"] == "ok"
    assert report["foreign_key_violations"] == 0
    assert report["manifest"]["sha256_match"] is True
    assert report["manifest"]["row_counts_match"] is True
    assert report["row_counts"]["customers"] == 1
    with pytest.raises(NotFoundError):
        verify_backup(tmp_path / "nope.db")


def test_verify_backup_detects_tampering_and_corruption(db, actor, tmp_path) -> None:
    create_customer(db, actor=actor, name="Acme")
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    backup = tmp_path / "b" / result["path"].split("/")[-1]
    # Tamper with the data: hash and counts no longer match the manifest.
    conn = sqlite3.connect(backup)
    conn.execute("INSERT INTO customers (name, created_at) VALUES ('Mallory', '2026-01-01')")
    conn.commit()
    conn.close()
    report = verify_backup(backup)
    assert report["status"] == "error"
    assert report["exit_code"] == 1
    codes = {problem["code"] for problem in report["problems"]}
    assert "backup_manifest_sha256_mismatch" in codes
    assert "backup_manifest_row_counts_mismatch" in codes
    # Corrupt the file itself.
    data = bytearray(backup.read_bytes())
    data[100:200] = b"\xff" * 100
    backup.write_bytes(bytes(data))
    report = verify_backup(backup)
    assert report["status"] == "error"
    assert report["problems"]


def test_verify_backup_fk_violation_and_not_standfast(db, actor, tmp_path) -> None:
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    backup = tmp_path / "b" / result["path"].split("/")[-1]
    conn = sqlite3.connect(backup)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO sites (customer_id, name, created_at) VALUES (999, 'Ghost', '2026-01-01')"
    )
    conn.commit()
    conn.close()
    with pytest.raises(NotFoundError):
        verify_backup(backup, manifest_path=tmp_path / "absent.json")
    # Without its manifest, the FK violation alone fails verification.
    (tmp_path / "b" / (backup.name + ".manifest.json")).unlink()
    report = verify_backup(backup)
    assert report["manifest"]["present"] is False
    assert report["foreign_key_violations"] == 1
    assert report["status"] == "error"
    plain = tmp_path / "plain.db"
    conn = sqlite3.connect(plain)
    conn.execute("CREATE TABLE things (id INTEGER)")
    conn.commit()
    conn.close()
    report = verify_backup(plain)
    assert report["status"] == "error"
    assert report["problems"][0]["code"] == "backup_not_standfast"

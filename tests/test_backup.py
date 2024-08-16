from __future__ import annotations
import sys

import hashlib
import json
import sqlite3
import stat
from pathlib import Path

import pytest

from standfast.analytics.core import audit_trail
from standfast.backup import create_backup, list_backups, restore_confirmation_token, verify_backup
from standfast.catalogue import create_customer, list_customers
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.restore import restore_backup
from standfast.store import Database


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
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


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_create_backup_same_second_gets_suffix(tmp_path, actor) -> None:
    # Fixed clock: both backups land in the same second by construction,
    # not by hoping the machine is fast enough.
    from datetime import datetime, timezone

    fixed = Database(
        tmp_path / "fixed.db",
        now_fn=lambda: datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc),
    )
    fixed.initialise()
    first = create_backup(fixed, actor=actor, output_dir=tmp_path / "b")
    second = create_backup(fixed, actor=actor, output_dir=tmp_path / "b")
    assert first["path"] != second["path"]
    assert second["path"].endswith("-2.db")


def test_create_backup_requires_actor(db, tmp_path) -> None:
    with pytest.raises(ValidationError):
        create_backup(db, actor=" ", output_dir=tmp_path)
    assert not list(tmp_path.glob("standfast-backup-*"))


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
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


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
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


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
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


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_restore_to_new_path_verified_and_audited(db, actor, tmp_path) -> None:
    create_customer(db, actor=actor, name="Acme")
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    target = tmp_path / "restored" / "yard.db"
    report = restore_backup(result["path"], target, actor=actor)
    assert report["overwritten"] is False
    assert report["verified_before"] and report["verified_after"]
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    restored = Database(target)
    assert list_customers(restored)[0]["name"] == "Acme"
    assert audit_trail(restored, entity_type="backup")[0]["action"] == "data.restore"


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_restore_refuses_existing_without_token_and_preserves_safety_copy(
    db, actor, tmp_path
) -> None:
    create_customer(db, actor=actor, name="Acme")
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    live = Database(tmp_path / "live.db")
    live.initialise()
    create_customer(live, actor=actor, name="Live Customer")
    with pytest.raises(ConflictError) as raised:
        restore_backup(result["path"], live.path, actor=actor)
    assert raised.value.code == "restore_target_exists"
    with pytest.raises(ValidationError) as raised:
        restore_backup(result["path"], live.path, actor=actor, overwrite=True)
    assert raised.value.code == "restore_confirmation_required"
    with pytest.raises(ValidationError):
        restore_backup(
            result["path"],
            live.path,
            actor=actor,
            overwrite=True,
            confirmation_token="deadbeefdeadbeef",
        )
    assert list_customers(live)[0]["name"] == "Live Customer"
    token = restore_confirmation_token(result["sha256"], live.path)
    report = restore_backup(
        result["path"], live.path, actor=actor, overwrite=True, confirmation_token=token
    )
    assert report["overwritten"] is True
    assert report["safety_copy"] is not None
    safety = Database(report["safety_copy"])
    assert list_customers(safety)[0]["name"] == "Live Customer"
    assert list_customers(Database(live.path))[0]["name"] == "Acme"


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_restore_refuses_corrupt_backup_and_self_target(db, actor, tmp_path) -> None:
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    backup = tmp_path / "b" / result["path"].split("/")[-1]
    with pytest.raises(ValidationError) as raised:
        restore_backup(backup, backup, actor=actor)
    assert raised.value.code == "restore_target_is_backup"
    data = bytearray(backup.read_bytes())
    data[100:200] = b"\xff" * 100
    backup.write_bytes(bytes(data))
    target = tmp_path / "restored.db"
    with pytest.raises(ConflictError) as raised:
        restore_backup(backup, target, actor=actor)
    assert raised.value.code == "backup_verify_failed"
    assert not target.exists()


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_list_backups(db, actor, tmp_path) -> None:
    create_backup(db, actor=actor, output_dir=tmp_path / "b")
    create_backup(db, actor=actor, output_dir=tmp_path / "b")
    (tmp_path / "b" / "live.db").write_bytes(b"not a backup")
    entries = list_backups(tmp_path / "b")
    assert len(entries) == 2
    assert all(entry["manifest_present"] for entry in entries)
    assert all(entry["sha256_match"] is True for entry in entries)
    assert entries[0]["schema_version"] >= 11
    with pytest.raises(NotFoundError):
        list_backups(tmp_path / "missing")


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_verify_older_schema_warns_and_newer_fails(db, actor, tmp_path) -> None:
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    backup = tmp_path / "b" / result["path"].split("/")[-1]
    (tmp_path / "b" / (backup.name + ".manifest.json")).unlink()
    conn = sqlite3.connect(backup)
    conn.execute(
        "DELETE FROM schema_migrations WHERE version = (SELECT MAX(version) FROM schema_migrations)"
    )
    conn.commit()
    conn.close()
    report = verify_backup(backup)
    assert report["status"] == "ok"
    assert report["warnings"][0]["code"] == "backup_schema_older"
    conn = sqlite3.connect(backup)
    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (99, '2026-01-01')")
    conn.commit()
    conn.close()
    report = verify_backup(backup)
    assert report["status"] == "error"
    assert report["problems"][0]["code"] == "backup_schema_too_new"


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_restore_refuses_live_wal_and_orphan_manifest(db, actor, tmp_path) -> None:
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    target = tmp_path / "live.db"
    target.write_bytes(b"old")
    Path(str(target) + "-wal").write_bytes(b"live wal")
    with pytest.raises(ConflictError) as raised:
        restore_backup(result["path"], target, actor=actor, overwrite=True, confirmation_token="x")
    assert raised.value.code == "restore_target_in_use"
    orphan = tmp_path / "orphan.db"
    Path(str(orphan) + ".manifest.json").write_text("{}")
    with pytest.raises(ConflictError) as raised:
        restore_backup(result["path"], orphan, actor=actor)
    assert raised.value.code == "restore_target_manifest_exists"


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_restore_overwrite_non_database_target_preserves_bytes_and_manifest(
    db, actor, tmp_path
) -> None:
    result = create_backup(db, actor=actor, output_dir=tmp_path / "b")
    target = tmp_path / "live.db"
    target.write_bytes(b"not a database at all")
    Path(str(target) + ".manifest.json").write_text('{"old": true}')
    token = restore_confirmation_token(result["sha256"], target)
    report = restore_backup(
        result["path"], target, actor=actor, overwrite=True, confirmation_token=token
    )
    safety = Path(report["safety_copy"])
    assert safety.read_bytes() == b"not a database at all"
    assert Path(str(safety) + ".manifest.json").read_text() == '{"old": true}'
    assert not Path(str(target) + ".manifest.json").exists()
    assert verify_backup(target)["status"] == "ok"


def test_list_backups_invalid_manifest_and_no_manifest(db, actor, tmp_path) -> None:
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "standfast-backup-20260101T000000Z.db").write_bytes(b"x")
    broken = folder / "standfast-backup-20260102T000000Z.db"
    broken.write_bytes(b"y")
    Path(str(broken) + ".manifest.json").write_text("not json")
    entries = list_backups(folder)
    assert entries[0]["manifest_present"] is False
    assert entries[0]["sha256_match"] is None
    assert entries[1]["manifest_invalid"] is True

"""Backup, verification and restore of the whole database file.

A backup is a consistent copy of the SQLite file made with SQLite's
online backup API -- safe while the database is in use, unlike copying
the file under a running yard -- plus a JSON manifest beside it
naming the schema version, the row count of every table, the file
size and its SHA-256. Both files are ``0600``: a backup is the whole
business in one file.

Verification re-opens a backup read-only and checks integrity,
foreign keys, schema version and, when a manifest is present, that
the hash, size and row counts still match it. Restore copies a
verified backup to a *new* path by default; overwriting an existing
database needs an explicit flag and a confirmation token derived
from the backup hash and the target path (see
:func:`restore_confirmation_token` and docs/data.md), and the
overwritten file is first preserved as a pre-restore safety copy.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from standfast import __version__
from standfast.data_export import write_export_file
from standfast.migrations import MIGRATIONS
from standfast.store import Database, Row
from standfast.validate import require_actor

BACKUP_FORMAT = "standfast-backup"
BACKUP_FORMAT_VERSION = 1
SUPPORTED_SCHEMA_VERSION = MIGRATIONS[-1][0]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _user_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
        " AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [str(row[0]) for row in rows]


def _row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in _user_tables(conn):
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608 - fixed names
        counts[table] = int(row[0])
    return counts


def _schema_version(conn: sqlite3.Connection) -> int | None:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if row is None:
        return None
    version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    return int(version[0]) if version is not None and version[0] is not None else 0


def _connect_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30.0)


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _backup_filename(db: Database) -> str:
    moment = datetime.fromisoformat(db.now_iso())
    return moment.strftime("standfast-backup-%Y%m%dT%H%M%SZ.db")


def create_backup(db: Database, *, actor: str, output_dir: str | Path | None = None) -> Row:
    """Back up the database into ``output_dir`` with a manifest.

    The file name is timestamped to the second; a second backup in
    the same second gets a numeric suffix rather than replacing the
    first. The manifest describes the backup file as written (row
    counts read back from the copy), and the backup itself is
    audited in the source database afterwards -- so the audit row
    recording a backup is never inside that same backup.
    """
    actor = require_actor(actor)
    db.require_initialised()
    directory = Path(output_dir) if output_dir is not None else db.path.parent
    directory.mkdir(parents=True, exist_ok=True)
    name = _backup_filename(db)
    target = directory / name
    suffix = 2
    while target.exists() or Path(str(target) + ".manifest.json").exists():
        target = directory / f"{name[:-3]}-{suffix}.db"
        suffix += 1
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        source = sqlite3.connect(db.path, timeout=30.0)
        try:
            destination = sqlite3.connect(target, timeout=30.0)
            try:
                source.backup(destination)
                # A standalone file, not a WAL pair: the backup must
                # be complete in the one file the manifest hashes.
                destination.execute("PRAGMA journal_mode = DELETE")
            finally:
                destination.close()
        finally:
            source.close()
        os.chmod(target, 0o600)
        with target.open("rb") as handle:
            os.fsync(handle.fileno())
        _fsync_dir(directory)
        with _connect_readonly(target) as conn:
            schema_version = _schema_version(conn)
            row_counts = _row_counts(conn)
        manifest: Row = {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_FORMAT_VERSION,
            "standfast_version": __version__,
            "created_at": db.now_iso(),
            "source_database": db.path.name,
            "backup_file": target.name,
            "schema_version": schema_version,
            "row_counts": row_counts,
            "bytes": target.stat().st_size,
            "sha256": _sha256_file(target),
        }
        manifest_path = Path(str(target) + ".manifest.json")
        write_export_file(manifest_path, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    except BaseException:
        # Never leave a backup-looking file that is not a backup.
        for leftover in (target, Path(str(target) + ".manifest.json")):
            if leftover.exists():
                leftover.unlink()
        raise
    with db.transaction() as conn:
        db.audit(
            conn,
            actor=actor,
            action="data.backup_create",
            entity_type="backup",
            entity_id=None,
            detail={
                "backup_file": target.name,
                "sha256": manifest["sha256"],
                "schema_version": schema_version,
            },
        )
    return {
        "path": str(target),
        "manifest_path": str(manifest_path),
        "created_at": manifest["created_at"],
        "schema_version": schema_version,
        "row_counts": row_counts,
        "bytes": manifest["bytes"],
        "sha256": manifest["sha256"],
    }

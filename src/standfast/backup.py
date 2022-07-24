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
from standfast.errors import NotFoundError, ValidationError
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


def _load_manifest(manifest_path: Path) -> Row:
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(
            f"backup manifest {manifest_path} is unreadable: {exc}",
            code="backup_manifest_invalid",
        ) from exc
    if not isinstance(payload, dict) or payload.get("format") != BACKUP_FORMAT:
        raise ValidationError(
            f"{manifest_path} is not a Standfast backup manifest",
            code="backup_manifest_invalid",
        )
    return payload


def verify_backup(path: str | Path, *, manifest_path: str | Path | None = None) -> Row:
    """Verify a backup file, returning a report rather than raising.

    A missing backup file raises :class:`NotFoundError`; everything
    wrong with a file that exists -- corruption, foreign-key
    violations, a schema from a newer Standfast, a manifest whose
    hash or row counts no longer match -- is a ``problems`` entry in
    the report with ``status: "error"`` and ``exit_code`` 1, so a
    scheduled verification job can alert on the report itself. An
    older schema is a warning, not a problem: restore it, then run
    ``init`` to migrate.
    """
    backup = Path(path)
    if not backup.exists():
        raise NotFoundError(f"backup {backup} does not exist", code="backup_not_found")
    manifest_file: Path | None
    if manifest_path is not None:
        manifest_file = Path(manifest_path)
        if not manifest_file.exists():
            raise NotFoundError(
                f"backup manifest {manifest_file} does not exist",
                code="backup_manifest_not_found",
            )
    else:
        sidecar = Path(str(backup) + ".manifest.json")
        manifest_file = sidecar if sidecar.exists() else None

    problems: list[Row] = []
    warnings: list[Row] = []
    report: Row = {
        "path": str(backup),
        "status": "ok",
        "exit_code": 0,
        "bytes": backup.stat().st_size,
        "sha256": _sha256_file(backup),
        "schema_version": None,
        "supported_schema_version": SUPPORTED_SCHEMA_VERSION,
        "integrity": None,
        "foreign_key_violations": None,
        "row_counts": None,
        "manifest": {
            "present": manifest_file is not None,
            "path": str(manifest_file) if manifest_file else None,
        },
        "problems": problems,
        "warnings": warnings,
    }
    manifest: Row | None = None
    if manifest_file is not None:
        try:
            manifest = _load_manifest(manifest_file)
        except ValidationError as exc:
            problems.append({"code": exc.code, "message": exc.message})
    try:
        conn = _connect_readonly(backup)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            report["integrity"] = str(integrity[0]) if integrity else None
            if report["integrity"] != "ok":
                problems.append(
                    {
                        "code": "backup_integrity_failed",
                        "message": f"integrity check failed: {report['integrity']}",
                    }
                )
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            report["foreign_key_violations"] = len(violations)
            if violations:
                problems.append(
                    {
                        "code": "backup_fk_violations",
                        "message": f"{len(violations)} foreign-key violation(s) found",
                    }
                )
            report["schema_version"] = _schema_version(conn)
            report["row_counts"] = _row_counts(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        problems.append(
            {"code": "backup_unreadable", "message": f"cannot read backup as SQLite: {exc}"}
        )
    if report["schema_version"] is None and not problems:
        problems.append(
            {
                "code": "backup_not_standfast",
                "message": "no schema_migrations table; not a Standfast database",
            }
        )
    elif isinstance(report["schema_version"], int):
        if report["schema_version"] > SUPPORTED_SCHEMA_VERSION:
            problems.append(
                {
                    "code": "backup_schema_too_new",
                    "message": f"schema version {report['schema_version']} is newer than "
                    f"this Standfast supports ({SUPPORTED_SCHEMA_VERSION})",
                }
            )
        elif report["schema_version"] < SUPPORTED_SCHEMA_VERSION:
            warnings.append(
                {
                    "code": "backup_schema_older",
                    "message": f"schema version {report['schema_version']} predates "
                    f"{SUPPORTED_SCHEMA_VERSION}; run 'standfast init' after restoring",
                }
            )
    if manifest is not None:
        checks = {
            "sha256_match": manifest.get("sha256") == report["sha256"],
            "bytes_match": manifest.get("bytes") == report["bytes"],
            "schema_version_match": manifest.get("schema_version") == report["schema_version"],
            "row_counts_match": manifest.get("row_counts") == report["row_counts"],
        }
        report["manifest"].update(checks)
        for name, matched in checks.items():
            if not matched:
                problems.append(
                    {
                        "code": f"backup_manifest_{name.removesuffix('_match')}_mismatch",
                        "message": (
                            f"manifest {name.removesuffix('_match')} does not match the backup file"
                        ),
                    }
                )
    if problems:
        report["status"] = "error"
        report["exit_code"] = 1
    return report


def restore_confirmation_token(backup_sha256: str, target: str | Path) -> str:
    """The confirmation token for overwriting ``target`` from a backup.

    The token binds one backup (by hash) to one target path: it
    cannot be reused for a different backup or a different database.
    It is a deliberate-confirmation device, not authentication --
    anyone who can read the backup can compute it, exactly as anyone
    who can read the database file already owns the data. Its job is
    to make overwriting a live database a two-step, copy-the-token
    act that no script does by accident. Obtain it with
    ``standfast backup restore-token BACKUP --to TARGET``.
    """
    material = f"{backup_sha256}:{Path(target).resolve()}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def list_backups(directory: str | Path) -> list[Row]:
    """Backups in a directory, oldest first, with manifest status.

    Only files with a manifest or the backup naming pattern are
    listed, so a live database sharing the directory is not mistaken
    for a backup. ``sha256_match`` is computed, not trusted from the
    manifest, so a tampered backup shows up in the listing; full
    verification remains ``backup verify``.
    """
    folder = Path(directory)
    if not folder.exists():
        raise NotFoundError(
            f"backup directory {folder} does not exist", code="backup_dir_not_found"
        )
    results: list[Row] = []
    for candidate in sorted(folder.glob("*.db")):
        manifest_file = Path(str(candidate) + ".manifest.json")
        if not manifest_file.exists() and not candidate.name.startswith("standfast-backup-"):
            continue
        entry: Row = {
            "path": str(candidate),
            "name": candidate.name,
            "bytes": candidate.stat().st_size,
            "manifest_present": manifest_file.exists(),
            "created_at": None,
            "schema_version": None,
            "sha256_match": None,
        }
        if manifest_file.exists():
            try:
                manifest = _load_manifest(manifest_file)
            except ValidationError:
                entry["manifest_invalid"] = True
            else:
                entry["created_at"] = manifest.get("created_at")
                entry["schema_version"] = manifest.get("schema_version")
                entry["sha256_match"] = manifest.get("sha256") == _sha256_file(candidate)
        results.append(entry)
    return results

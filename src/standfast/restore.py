"""Restore a verified backup to a database path.

Restore is the most destructive operation Standfast has, so its
rules are strict and stated here:

* The backup is verified first (integrity, foreign keys, schema,
  manifest). A backup that fails verification is never restored.
* The target must be a new path. Overwriting an existing database
  requires ``overwrite=True`` *and* the confirmation token bound to
  this backup and this target (see
  :func:`standfast.backup.restore_confirmation_token`); the file
  being overwritten is first preserved as a timestamped pre-restore
  safety copy beside it.
* A target with a live WAL sidecar is refused: something may still
  have the database open, and replacing the file under it would
  corrupt both copies.
* The copy lands in a temporary sibling, is verified there, and only
  then renamed into place; the restored database is verified again
  after the rename and carries an audit row recording the restore.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from standfast.backup import restore_confirmation_token, verify_backup
from standfast.errors import ConflictError, DatabaseError, ValidationError
from standfast.store import Database, Row
from standfast.validate import require_actor


def _sidecar(target: Path, suffix: str) -> Path:
    return Path(str(target) + suffix)


def _safety_copy(target: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safety = target.with_name(f"{target.name}.pre-restore-{stamp}.db")
    counter = 2
    while safety.exists():
        safety = target.with_name(f"{target.name}.pre-restore-{stamp}-{counter}.db")
        counter += 1
    try:
        source = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=30.0)
        try:
            destination = sqlite3.connect(safety, timeout=30.0)
            try:
                source.backup(destination)
                destination.execute("PRAGMA journal_mode = DELETE")
            finally:
                destination.close()
        finally:
            source.close()
    except sqlite3.Error:
        # The file being overwritten may not even be a database; a
        # byte copy still preserves whatever it was.
        if safety.exists():
            safety.unlink()
        shutil.copyfile(target, safety)
    os.chmod(safety, 0o600)
    manifest = _sidecar(target, ".manifest.json")
    if manifest.exists():
        shutil.copyfile(manifest, _sidecar(safety, ".manifest.json"))
        os.chmod(_sidecar(safety, ".manifest.json"), 0o600)
        manifest.unlink()
    return safety


def restore_backup(
    backup_path: str | Path,
    target_path: str | Path,
    *,
    actor: str,
    overwrite: bool = False,
    confirmation_token: str | None = None,
    manifest_path: str | Path | None = None,
) -> Row:
    """Restore ``backup_path`` to ``target_path``; see module rules."""
    actor = require_actor(actor)
    backup = Path(backup_path)
    target = Path(target_path)
    if backup.resolve() == target.resolve():
        raise ValidationError(
            "restore target is the backup file itself", code="restore_target_is_backup"
        )
    verification = verify_backup(backup, manifest_path=manifest_path)
    if verification["status"] != "ok":
        problems = "; ".join(problem["message"] for problem in verification["problems"])
        raise ConflictError(
            f"backup {backup} failed verification and will not be restored: {problems}",
            code="backup_verify_failed",
        )
    wal = _sidecar(target, "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        raise ConflictError(
            f"{target} has a live write-ahead log ({wal}); stop anything using "
            "the database and checkpoint it before restoring over it",
            code="restore_target_in_use",
        )
    target_manifest = _sidecar(target, ".manifest.json")
    overwritten = target.exists()
    if overwritten and not overwrite:
        raise ConflictError(
            f"{target} already exists; restore to a new path, or pass overwrite "
            "with the confirmation token to replace it",
            code="restore_target_exists",
        )
    if not overwritten and target_manifest.exists():
        raise ConflictError(
            f"{target_manifest} exists without its database; move it aside first",
            code="restore_target_manifest_exists",
        )
    if overwritten and overwrite:
        expected = restore_confirmation_token(str(verification["sha256"]), target)
        if confirmation_token != expected:
            raise ValidationError(
                "overwriting an existing database requires the confirmation token "
                f"for this backup and target (standfast backup restore-token {backup} "
                f"--to {target})",
                code="restore_confirmation_required",
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    safety_copy: Path | None = None
    if overwritten:
        safety_copy = _safety_copy(target)
    fd, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=".standfast-restore-")
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        source = sqlite3.connect(f"file:{backup}?mode=ro", uri=True, timeout=30.0)
        try:
            destination = sqlite3.connect(temporary, timeout=30.0)
            try:
                source.backup(destination)
                destination.execute("PRAGMA journal_mode = DELETE")
            finally:
                destination.close()
        finally:
            source.close()
        os.chmod(temporary, 0o600)
        staged = verify_backup(temporary)
        if staged["status"] != "ok" or staged["row_counts"] != verification["row_counts"]:
            raise DatabaseError(
                "staged restore does not match the verified backup; target untouched",
                code="restore_stage_mismatch",
            )
        os.replace(temporary, target)
    except BaseException:
        if temporary.exists():
            temporary.unlink()
        raise
    os.chmod(target, 0o600)
    restored = Database(target)
    with restored.transaction() as conn:
        restored.audit(
            conn,
            actor=actor,
            action="data.restore",
            entity_type="backup",
            entity_id=None,
            detail={
                "backup_file": backup.name,
                "backup_sha256": verification["sha256"],
                "overwritten": overwritten,
                "safety_copy": safety_copy.name if safety_copy else None,
            },
        )
    after = verify_backup(target)
    if after["status"] != "ok":
        raise DatabaseError(
            f"restored database {target} failed post-restore verification: "
            + "; ".join(problem["message"] for problem in after["problems"]),
            code="restore_verify_failed",
        )
    return {
        "path": str(target),
        "backup_path": str(backup),
        "backup_sha256": verification["sha256"],
        "schema_version": verification["schema_version"],
        "row_counts": verification["row_counts"],
        "overwritten": overwritten,
        "safety_copy": str(safety_copy) if safety_copy else None,
        "verified_before": True,
        "verified_after": True,
        "warnings": verification["warnings"],
    }

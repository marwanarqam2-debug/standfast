"""CLI commands for backup, verification and restore.

``backup create`` and ``backup restore`` mutate and require an actor;
``backup verify`` and ``backup restore-token`` only read. A failed
verification is a report with exit code 1, not an error message, so
scheduled checks can parse it.
"""

from __future__ import annotations

from typing import Any

from standfast.backup import create_backup, list_backups, restore_confirmation_token, verify_backup
from standfast.cli_args import CommandSpec, Handler, bind, cli_module
from standfast.errors import ConflictError
from standfast.restore import restore_backup

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "timestamped backup plus manifest (0600)",
        (("--output-dir", {"help": "directory for the backup"}),),
    ),
    (
        "list",
        "backups in a directory with manifest status",
        (("--dir", {"help": "directory to list"}),),
    ),
    (
        "verify",
        "integrity, foreign keys, schema, manifest",
        (("path", {"help": "backup file to verify"}), ("--manifest", {})),
    ),
    (
        "restore",
        "restore a verified backup to a new path",
        (
            ("path", {"help": "backup file to restore"}),
            ("--to", {"required": True, "help": "target database path"}),
            ("--manifest", {}),
            ("--overwrite", {"action": "store_true"}),
            ("--confirm-token", {"help": "token from 'backup restore-token'"}),
        ),
    ),
    (
        "restore-token",
        "print the overwrite confirmation token for a backup and target",
        (
            ("path", {"help": "backup file"}),
            ("--to", {"required": True, "help": "target database path"}),
        ),
    ),
)


def _list(db: Any, args: Any, _actor: Any) -> Any:
    return list_backups(args.dir if args.dir else db.path.parent)


def _verify(_db: Any, args: Any, _actor: Any) -> Any:
    return verify_backup(args.path, manifest_path=args.manifest)


def _restore(_db: Any, args: Any, actor: Any) -> Any:
    return restore_backup(
        args.path,
        args.to,
        actor=actor(args),
        overwrite=args.overwrite,
        confirmation_token=args.confirm_token,
        manifest_path=args.manifest,
    )


def _token(_db: Any, args: Any, _actor: Any) -> Any:
    verification = verify_backup(args.path)
    if verification["status"] != "ok":
        problems = "; ".join(p["message"] for p in verification["problems"])
        raise ConflictError(
            f"backup {args.path} failed verification; no token issued: {problems}",
            code="backup_verify_failed",
        )
    return {
        "backup_path": args.path,
        "target": args.to,
        "confirmation_token": restore_confirmation_token(str(verification["sha256"]), args.to),
    }


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("backup", "create"): bind(create_backup),
    ("backup", "list"): _list,
    ("backup", "verify"): _verify,
    ("backup", "restore"): _restore,
    ("backup", "restore-token"): _token,
}

register, register_reports, dispatch = cli_module(
    groups=(("backup", "back up, verify and restore the database", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)

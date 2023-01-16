"""CLI commands for backup, verification and restore.

``backup create`` and ``backup restore`` mutate and require an actor;
``backup verify`` and ``backup restore-token`` only read. A failed
verification is a report with exit code 1, not an error message, so
scheduled checks can parse it.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.backup import create_backup, list_backups, restore_confirmation_token, verify_backup
from standfast.cli_args import NOT_HANDLED
from standfast.errors import ConflictError
from standfast.restore import restore_backup
from standfast.store import Database


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    backup = sub.add_parser(
        "backup", help="back up, verify and restore the database"
    ).add_subparsers(dest="subcommand", required=True)
    create = backup.add_parser("create", help="timestamped backup plus manifest (0600)")
    create.add_argument(
        "--output-dir", help="directory for the backup (default: beside the database)"
    )
    listing = backup.add_parser("list", help="backups in a directory with manifest status")
    listing.add_argument("--dir", help="directory to list (default: beside the database)")
    verify = backup.add_parser("verify", help="integrity, foreign keys, schema, manifest")
    verify.add_argument("path", help="backup file to verify")
    verify.add_argument("--manifest", help="manifest path (default: beside the backup)")
    restore = backup.add_parser("restore", help="restore a verified backup to a new path")
    restore.add_argument("path", help="backup file to restore")
    restore.add_argument("--to", required=True, help="target database path")
    restore.add_argument("--manifest", help="manifest path (default: beside the backup)")
    restore.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing target (needs --confirm-token; a safety copy is kept)",
    )
    restore.add_argument(
        "--confirm-token", help="token from 'backup restore-token' for this backup and target"
    )
    token = backup.add_parser(
        "restore-token", help="print the overwrite confirmation token for a backup and target"
    )
    token.add_argument("path", help="backup file")
    token.add_argument("--to", required=True, help="target database path it would overwrite")


def dispatch(db: Database, args: argparse.Namespace, actor: Callable[[Any], str]) -> Any:
    if args.command != "backup":
        return NOT_HANDLED
    if args.subcommand == "create":
        return create_backup(db, actor=actor(args), output_dir=args.output_dir)
    if args.subcommand == "list":
        return list_backups(args.dir if args.dir else db.path.parent)
    if args.subcommand == "verify":
        return verify_backup(args.path, manifest_path=args.manifest)
    if args.subcommand == "restore":
        return restore_backup(
            args.path,
            args.to,
            actor=actor(args),
            overwrite=args.overwrite,
            confirmation_token=args.confirm_token,
            manifest_path=args.manifest,
        )
    if args.subcommand == "restore-token":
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
    return NOT_HANDLED

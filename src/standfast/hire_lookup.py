"""The one hire fetch-or-raise, below every hire consumer.

``hires`` imports inspections and inspections imports scaffold
tags, so the lookup cannot live in ``hires`` without a cycle for
the tag module. It lives here, dependency-light, and ``hires``
re-exports it so existing imports keep working.
"""

from __future__ import annotations

import sqlite3

from standfast.store import Row, require_row


def hire_row(conn: sqlite3.Connection, hire_id: int) -> Row:
    """The hire with ``hire_id`` or a typed not-found; one home."""
    return require_row(
        conn,
        "SELECT * FROM hires WHERE id = ?",
        (hire_id,),
        f"hire {hire_id} does not exist",
        code="hire_not_found",
    )

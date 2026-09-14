"""The one hire fetch-or-raise, below every hire consumer.

``hires`` imports inspections and inspections imports scaffold
tags, so the lookup cannot live in ``hires`` without a cycle for
the tag module. It lives here, dependency-light, and ``hires``
re-exports it so existing imports keep working.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import NotFoundError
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


def hire_line_for_sku(lines: list[Row], hire: Row, sku: str) -> Row:
    """The hire line for ``sku`` or the shared typed not-found."""
    line = next((row for row in lines if row["sku"] == sku), None)
    if line is None:
        raise NotFoundError(
            f"hire {hire['reference']} has no line for {sku}",
            code="hire_line_not_found",
        )
    return line

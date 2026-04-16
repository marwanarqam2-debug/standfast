"""Row fetch helpers for the SQLite store.

Split from :mod:`standfast.store` at the row seam: ``Database``
owns connections, migrations, transactions and audit; these
helpers own turning a caller-constant query with bound parameters
into plain dict rows, or a typed not-found where the caller names
one. ``store`` re-exports them, so call sites keep one import home.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from standfast.errors import NotFoundError

if TYPE_CHECKING:
    from standfast.store import Database

Row = dict[str, Any]


def fetch_one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> Row | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def fetch_all(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> list[Row]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def require_row(
    conn: sqlite3.Connection,
    sql: str,
    params: Sequence[Any],
    message: str,
    *,
    code: str,
) -> Row:
    """Fetch one row or raise the caller's typed not-found error.

    Every domain module used to repeat fetch/check/raise/return for its
    ``_x_row`` helper; the message and stable code stay with the caller,
    the mechanics live here. ``sql`` is always a caller constant with
    bound parameters, never assembled from input.
    """
    row = fetch_one(conn, sql, params)
    if row is None:
        raise NotFoundError(message, code=code)
    return row


def filtered_rows(
    db: Database,
    base_sql: str,
    *,
    filters: dict[str, Any] | None = None,
    suffix: str = "",
) -> list[Row]:
    """Run a list query with optional equality/range filters.

    ``filters`` maps a clause template (``"status = ?"``,
    ``"due_on <= ?"``) to its bound value; ``None`` values skip
    the clause. ``base_sql``, clause templates and ``suffix`` are
    caller constants, never input; values are bound parameters.
    This replaces the clauses/params/where boilerplate every
    ``list_*`` service used to repeat.
    """
    clauses: list[str] = []
    params: list[Any] = []
    for clause, value in (filters or {}).items():
        if value is not None:
            clauses.append(clause)
            params.append(value)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(conn, f"{base_sql}{where}{suffix}", tuple(params))


def fetch_required(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> Row:
    """Fetch a row the caller has just written or already proven.

    Replaces the fetch/assert/return triple that followed inserts
    and updates across the domain modules. A missing row here is a
    programming error, not user input, so it raises ``AssertionError``
    with the query named rather than a typed domain error.
    """
    row = fetch_one(conn, sql, params)
    if row is None:
        raise AssertionError(f"expected row missing for query: {sql}")
    return row

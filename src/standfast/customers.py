"""Customer lookup: the one home for "this customer or a typed error".

Split from :mod:`standfast.catalogue` because receivables needs the
same lookup and catalogue already depends on receivables for the
customer-close guard -- a shared leaf module breaks the cycle and
deletes the duplicated copy receivables used to carry.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import NotFoundError
from standfast.store import Database, Row, fetch_one


def customer_row(conn: sqlite3.Connection, customer_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if row is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    return row


def get_customer(db: Database, customer_id: int) -> Row:
    """Customer with their latest credit snapshot, if one exists."""
    with db.read() as conn:
        row = customer_row(conn, customer_id)
        row["latest_credit_snapshot"] = fetch_one(
            conn,
            "SELECT * FROM credit_score_snapshots WHERE customer_id = ?"
            " ORDER BY as_of DESC, id DESC LIMIT 1",
            (customer_id,),
        )
        return row

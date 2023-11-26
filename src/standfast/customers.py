"""Customer lookup: the one home for "this customer or a typed error".

Split from :mod:`standfast.catalogue` because receivables needs the
same lookup and catalogue already depends on receivables for the
customer-close guard -- a shared leaf module breaks the cycle and
deletes the duplicated copy receivables used to carry.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_one, require_row


def customer_row(conn: sqlite3.Connection, customer_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM customers WHERE id = ?",
        (customer_id,),
        f"customer {customer_id} does not exist",
        code="customer_not_found",
    )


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


def require_site_for_customer(conn: sqlite3.Connection, *, site_id: int, customer_id: int) -> Row:
    """The site, refusing a missing site or another customer's site.

    Hire and quote creation carried identical copies of this check;
    the typed errors (``site_not_found`` /
    ``site_customer_mismatch``) are the contract both callers share.
    """
    site = require_row(
        conn,
        "SELECT * FROM sites WHERE id = ?",
        (site_id,),
        f"site {site_id} does not exist",
        code="site_not_found",
    )
    if int(site["customer_id"]) != customer_id:
        raise ValidationError(
            f"site {site_id} belongs to customer {site['customer_id']}, not customer {customer_id}",
            code="site_customer_mismatch",
        )
    return site

"""The component availability view, defined once.

Migrations 19, 26 and 38 each rebuild ``component_availability``
as new pools join the arithmetic (cross-hired units, hire-purchase
commitments, quarantined stock). The three rebuilds used to carry
near-identical copies of the whole view -- the largest duplicated
block in the codebase. This builder is the one definition: each
migration states which pools existed at its point in history and
gets back exactly the SQL it shipped with, byte for byte, so the
migration history is unchanged while the definition cannot drift
between rebuilds.

Pool meanings, in the order they joined:

* committed -- units promised to reserved/on-hire hires.
* cross_hired -- borrowed units physically in hand.
* hp_committed -- units promised to hire-purchase agreements.
* owned_available -- owned serviceable stock not promised out.
* available -- owned_available plus cross-hired units in hand:
  what can honestly be promised to the next hire.
"""

from __future__ import annotations

_COMMITTED = """    COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0)"""

_CROSS_HIRED = """    COALESCE((
        SELECT SUM(x.received_quantity - x.returned_quantity
                   - x.written_off_quantity)
        FROM cross_hire_orders x
        WHERE x.component_id = c.id
          AND x.status IN ('part_received', 'received', 'part_returned')
    ), 0)"""

_HP_COMMITTED = """    COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0)"""


def availability_view(*, cross_hire: bool, hire_purchase: bool, quarantine: bool) -> str:
    """DROP + CREATE for the view with the pools that existed then.

    The flags are historical facts about the calling migration,
    not options: migration 19 has cross-hire only, 26 adds
    hire-purchase, 38 adds the quarantine pool to the owned base.
    """
    base = "    c.stock_total - c.stock_damaged - c.stock_lost"
    if quarantine:
        base += " - c.stock_quarantined"
    columns = [f"{_COMMITTED} AS committed"]
    if cross_hire:
        columns.append(f"{_CROSS_HIRED} AS cross_hired")
    if hire_purchase:
        columns.append(f"{_HP_COMMITTED} AS hp_committed")
    owned = base if quarantine else f"{base} - {_COMMITTED.lstrip()}"
    if quarantine:
        owned = f"{base}\n    - {_COMMITTED.lstrip()}"
    if hire_purchase:
        owned = f"{owned} - {_HP_COMMITTED.lstrip()}"
    columns.append(f"{owned} AS owned_available")
    available = base
    if cross_hire:
        available = f"{available}\n    + {_CROSS_HIRED.lstrip()}"
    available = f"{available}\n    - {_COMMITTED.lstrip()}"
    if hire_purchase:
        available = f"{available} - {_HP_COMMITTED.lstrip()}"
    columns.append(f"{available} AS available")
    body = ",\n".join(columns)
    return (
        "DROP VIEW component_availability;\n"
        "CREATE VIEW component_availability AS\n"
        "SELECT c.*,\n"
        f"{body}\n"
        "FROM components c;\n"
    )

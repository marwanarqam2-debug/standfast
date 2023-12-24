"""KPI snapshots: the headline numbers, frozen per day.

The registry below is the contract: every KPI key, its unit, what
it means, and how it is extracted from the live metrics snapshot.
Ratio KPIs are basis points computed exactly (half-up) from the
stored numerator and denominator, and are ``None`` when the
denominator is zero -- a yard with no serviceable stock has no
utilisation, not 0% utilisation.

Capture is idempotent per day: capturing again returns the stored
snapshot untouched unless ``replace`` is explicit, because a
snapshot that silently changes is not a snapshot.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.errors import NotFoundError
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_date_range

# (value, numerator, denominator); numerator/denominator only for ratios.
Extracted = tuple[int | None, int | None, int | None]


def _plain(value: Any) -> Extracted:
    return (int(value), None, None)


def _ratio(numerator: Any, denominator: Any) -> Extracted:
    num, den = int(numerator), int(denominator)
    value = round_half_up(Fraction(num * 10000, den)) if den else None
    return (value, num, den)


@dataclass(frozen=True)
class Kpi:
    key: str
    unit: str
    description: str
    extract: Callable[[Row], Extracted]


KPIS: tuple[Kpi, ...] = (
    Kpi(
        "hires_on_hire",
        "hires",
        "hires currently out",
        lambda m: _plain(m["hires"]["by_status"]["on_hire"]),
    ),
    Kpi(
        "hires_overdue",
        "hires",
        "on-hire hires past expected end",
        lambda m: _plain(m["hires"]["overdue"]),
    ),
    Kpi(
        "units_out",
        "units",
        "units outstanding on on-hire hires",
        lambda m: _plain(m["hires"]["units_out"]),
    ),
    Kpi(
        "units_committed",
        "units",
        "units promised to reserved and on-hire hires",
        lambda m: _plain(m["hires"]["units_committed"]),
    ),
    Kpi(
        "serviceable_stock",
        "units",
        "owned minus damaged minus lost",
        lambda m: _plain(m["stock"]["serviceable"]),
    ),
    Kpi(
        "available_units",
        "units",
        "serviceable units not committed",
        lambda m: _plain(m["stock"]["available"]),
    ),
    Kpi(
        "utilisation_bp",
        "bp",
        "committed units over serviceable stock",
        lambda m: _ratio(m["hires"]["units_committed"], m["stock"]["serviceable"]),
    ),
    Kpi(
        "customers_active",
        "customers",
        "active customers",
        lambda m: _plain(m["customers"]["by_status"]["active"]),
    ),
    Kpi(
        "jobs_overdue",
        "jobs",
        "open jobs scheduled before today",
        lambda m: _plain(m["jobs"]["overdue"]),
    ),
    Kpi(
        "inspections_overdue",
        "hires",
        "hires past their inspection due date",
        lambda m: _plain(m["inspections"]["overdue"]),
    ),
    Kpi(
        "open_critical_defects",
        "defects",
        "open critical inspection defects",
        lambda m: _plain(m["inspections"]["open_critical_defects"]),
    ),
    Kpi(
        "outstanding_cents",
        "cents",
        "positive invoice balances owed",
        lambda m: _plain(m["invoices"]["outstanding_cents"]),
    ),
    Kpi(
        "overdue_balance_cents",
        "cents",
        "overdue invoice balances",
        lambda m: _plain(m["invoices"]["overdue_balance_cents"]),
    ),
    Kpi(
        "revenue_invoiced_cents",
        "cents",
        "issued invoice totals, all time",
        lambda m: _plain(m["invoices"]["revenue_invoiced_cents"]),
    ),
    Kpi(
        "collected_cents",
        "cents",
        "payments collected, all time",
        lambda m: _plain(m["invoices"]["collected_cents"]),
    ),
    Kpi(
        "collection_bp",
        "bp",
        "collected over invoiced, all time",
        lambda m: _ratio(m["invoices"]["collected_cents"], m["invoices"]["revenue_invoiced_cents"]),
    ),
    Kpi(
        "quotes_total",
        "quotes",
        "quotes ever created",
        lambda m: _plain(m["quotes"]["quotes_total"]),
    ),
    Kpi(
        "quote_acceptance_bp",
        "bp",
        "accepted-or-converted over decided quotes",
        lambda m: _ratio(m["quotes"]["accepted_or_converted"], m["quotes"]["decided"]),
    ),
    Kpi(
        "quote_conversion_bp",
        "bp",
        "converted over accepted-or-converted quotes",
        lambda m: _ratio(m["quotes"]["converted"], m["quotes"]["accepted_or_converted"]),
    ),
    Kpi(
        "tenders_open_weighted_cents",
        "cents",
        "probability-weighted open tender value",
        lambda m: _plain(m["tenders"]["open_weighted_value_cents"]),
    ),
    Kpi(
        "tender_win_rate_bp",
        "bp",
        "won over won-plus-lost tenders",
        lambda m: _ratio(
            m["tenders"]["by_status"]["won"],
            m["tenders"]["by_status"]["won"] + m["tenders"]["by_status"]["lost"],
        ),
    ),
    Kpi(
        "hp_arrears_cents",
        "cents",
        "hire-purchase instalments due and unpaid",
        lambda m: _plain(m["hire_purchase"]["arrears_cents"]),
    ),
    Kpi(
        "gate_on_site",
        "movements",
        "vehicles/visitors currently on site",
        lambda m: _plain(m["gate"]["on_site"]),
    ),
    Kpi(
        "intake_pending",
        "orders",
        "EDI orders awaiting a decision",
        lambda m: _plain(m["intake"]["by_status"]["pending"]),
    ),
    Kpi(
        "webhook_queued_events",
        "events",
        "webhook events waiting in the outbox",
        lambda m: _plain(m["webhooks"]["by_status"]["queued"]),
    ),
    Kpi(
        "webhook_dead_events",
        "events",
        "webhook events dead-lettered after exhausting attempts",
        lambda m: _plain(m["webhooks"]["by_status"]["dead"]),
    ),
    Kpi(
        "training_waitlisted",
        "bookings",
        "members waitlisted for a training place",
        lambda m: _plain(m["training"]["waitlisted"]),
    ),
)

KPI_KEYS: tuple[str, ...] = tuple(kpi.key for kpi in KPIS)
_BY_KEY = {kpi.key: kpi for kpi in KPIS}


def kpi_definition(key: str) -> Kpi:
    cleaned = key.strip().lower()
    if cleaned not in _BY_KEY:
        raise NotFoundError(
            f"unknown KPI {key!r}; known keys: {', '.join(KPI_KEYS)}", code="kpi_unknown"
        )
    return _BY_KEY[cleaned]


def list_kpi_definitions() -> list[Row]:
    return [{"key": kpi.key, "unit": kpi.unit, "description": kpi.description} for kpi in KPIS]


def _snapshot_row(conn: sqlite3.Connection, snapshot_id: int) -> Row:
    snapshot = fetch_one(conn, "SELECT * FROM kpi_snapshots WHERE id = ?", (snapshot_id,))
    assert snapshot is not None
    values = fetch_all(
        conn,
        "SELECT kpi_key, value, numerator, denominator, unit FROM kpi_snapshot_values"
        " WHERE snapshot_id = ? ORDER BY kpi_key",
        (snapshot_id,),
    )
    snapshot["values"] = {str(row["kpi_key"]): row for row in values}
    return snapshot


def capture_snapshot(db: Database, *, actor: str, as_of: date, replace: bool = False) -> Row:
    """Freeze today's (or ``as_of``'s) headline KPIs; idempotent per day."""
    actor = require_actor(actor)
    metrics = collect_metrics(db, as_of=as_of)
    extracted = [(kpi, kpi.extract(metrics)) for kpi in KPIS]
    with db.transaction() as conn:
        existing = fetch_one(
            conn, "SELECT id FROM kpi_snapshots WHERE as_of = ?", (as_of.isoformat(),)
        )
        if existing is not None and not replace:
            snapshot = _snapshot_row(conn, int(existing["id"]))
            snapshot["created"] = False
            snapshot["replaced"] = False
            return snapshot
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO kpi_snapshots (as_of, created_by, created_at) VALUES (?, ?, ?)",
                (as_of.isoformat(), actor, db.now_iso()),
            )
            snapshot_id = int(cursor.lastrowid or 0)
            created = True
        else:
            snapshot_id = int(existing["id"])
            conn.execute("DELETE FROM kpi_snapshot_values WHERE snapshot_id = ?", (snapshot_id,))
            conn.execute(
                "UPDATE kpi_snapshots SET replaced_by = ?, replaced_at = ? WHERE id = ?",
                (actor, db.now_iso(), snapshot_id),
            )
            created = False
        for kpi, (value, numerator, denominator) in extracted:
            conn.execute(
                "INSERT INTO kpi_snapshot_values"
                " (snapshot_id, kpi_key, value, numerator, denominator, unit)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (snapshot_id, kpi.key, value, numerator, denominator, kpi.unit),
            )
        db.audit(
            conn,
            actor=actor,
            action="kpi.capture" if created else "kpi.replace",
            entity_type="kpi_snapshot",
            entity_id=snapshot_id,
            detail={"as_of": as_of.isoformat(), "kpi_count": len(extracted)},
        )
        snapshot = _snapshot_row(conn, snapshot_id)
    snapshot["created"] = created
    snapshot["replaced"] = not created
    return snapshot


def get_snapshot(db: Database, *, as_of: date | None = None) -> Row:
    """One snapshot by day, or the latest when ``as_of`` is omitted."""
    with db.read() as conn:
        if as_of is None:
            row = fetch_one(conn, "SELECT id FROM kpi_snapshots ORDER BY as_of DESC LIMIT 1")
        else:
            row = fetch_one(
                conn, "SELECT id FROM kpi_snapshots WHERE as_of = ?", (as_of.isoformat(),)
            )
        if row is None:
            label = as_of.isoformat() if as_of else "any day"
            raise NotFoundError(
                f"no KPI snapshot for {label}; capture one first", code="kpi_snapshot_missing"
            )
        return _snapshot_row(conn, int(row["id"]))


def list_snapshots(
    db: Database, *, from_date: date | None = None, to_date: date | None = None
) -> list[Row]:
    if from_date is not None and to_date is not None:
        require_date_range(from_date, to_date, start_field="from", end_field="to")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT s.*, COUNT(v.id) AS value_count FROM kpi_snapshots s"
            " LEFT JOIN kpi_snapshot_values v ON v.snapshot_id = s.id"
            " WHERE (? IS NULL OR s.as_of >= ?) AND (? IS NULL OR s.as_of <= ?)"
            " GROUP BY s.id ORDER BY s.as_of",
            (
                from_date.isoformat() if from_date else None,
                from_date.isoformat() if from_date else None,
                to_date.isoformat() if to_date else None,
                to_date.isoformat() if to_date else None,
            ),
        )

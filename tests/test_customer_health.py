from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_customer
from standfast.customer_health import (
    band_for,
    customer_health,
    health_trend,
    health_watchlist,
    snapshot_all_health,
    snapshot_customer_health,
)
from standfast.errors import ConflictError
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.payments import record_payment
from standfast.store import Database

TODAY = date.today()


def issued(db: Database, actor: str, customer_id: int, *, issued_on: date) -> int:
    invoice = create_invoice(db, actor=actor, customer_id=customer_id, payment_terms_days=30)
    invoice_id = int(invoice["id"])
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=invoice_id,
        description="Scaffold hire",
        quantity=1,
        unit_price_cents=10_000,
    )
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=issued_on)
    return invoice_id


def test_new_customer_payment_component_is_none_not_invented(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="New Co")
    health = customer_health(db, int(customer["id"]), as_of=TODAY)
    assert health["components_bp"]["payment"] is None
    assert health["components_bp"]["disputes"] == 10_000
    # (0 utilisation + 2000 disputes + 0 tenure) / 6000 present weight.
    assert health["score_bp"] == 3333
    assert health["band"] == "at_risk"
    assert health["weights_bp"] == {
        "payment": 4000,
        "utilisation": 2500,
        "disputes": 2000,
        "tenure": 1500,
    }


def test_payment_component_exact_half_on_time(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    customer_id = int(customer["id"])
    on_time = issued(db, actor, customer_id, issued_on=TODAY - timedelta(days=90))
    record_payment(
        db,
        actor=actor,
        invoice_id=on_time,
        amount_cents=10_000,
        paid_on=TODAY - timedelta(days=70),
    )
    issued(db, actor, customer_id, issued_on=TODAY - timedelta(days=90))
    health = customer_health(db, customer_id, as_of=TODAY)
    assert health["components_bp"]["payment"] == 5000
    # (5000*4000 + 0 + 10000*2000 + 0) / 10000 = 4000 exactly.
    assert health["score_bp"] == 4000
    assert health["band"] == "watch"


def test_bands_at_boundaries() -> None:
    assert band_for(8000) == "strong"
    assert band_for(7999) == "stable"
    assert band_for(6000) == "stable"
    assert band_for(4000) == "watch"
    assert band_for(3999) == "at_risk"


def test_snapshot_replace_trend_and_watchlist(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    customer_id = int(customer["id"])
    snap = snapshot_customer_health(db, actor=actor, customer_id=customer_id, as_of=TODAY)
    assert snap["score_bp"] == 3333
    assert snap["payment_bp"] is None
    with pytest.raises(ConflictError) as exc:
        snapshot_customer_health(db, actor=actor, customer_id=customer_id, as_of=TODAY)
    assert exc.value.code == "health_snapshot_exists"
    snapshot_customer_health(db, actor=actor, customer_id=customer_id, as_of=TODAY, replace=True)
    later = TODAY + timedelta(days=365)
    snapshot_customer_health(db, actor=actor, customer_id=customer_id, as_of=later)
    trend = health_trend(db, customer_id)
    assert [row["as_of"] for row in trend] == [TODAY.isoformat(), later.isoformat()]
    assert trend[0]["score_delta_bp"] is None
    # Tenure 365/730 = half: (2000 + 750) / 6000 = 4583bp.
    assert trend[1]["score_bp"] == 4583
    assert trend[1]["score_delta_bp"] == 1250
    watch = health_watchlist(db, as_of=TODAY)
    assert [row["customer_id"] for row in watch] == [customer_id]
    result = snapshot_all_health(db, actor=actor, as_of=TODAY)
    assert result == {"as_of": TODAY.isoformat(), "created": 0, "skipped_existing": 1}


def test_health_cli_flow(cli) -> None:  # type: ignore[no-untyped-def]
    import json

    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    code, out, _ = cli("customer-health", "score", "1", as_json=True)
    assert code == 0, out
    assert json.loads(out)["components_bp"]["payment"] is None
    code, out, _ = cli("customer-health", "snapshot", "1", as_json=True)
    assert code == 0, out
    code, out, _ = cli("customer-health", "trend", "1", as_json=True)
    assert code == 0, out
    assert len(json.loads(out)) == 1
    code, out, _ = cli("report", "health-watchlist", as_json=True)
    assert code == 0, out
    assert json.loads(out)[0]["customer_id"] == 1

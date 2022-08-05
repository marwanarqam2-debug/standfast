"""Quotes: creation, pricing, lifecycle, expiry and conversion."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.quote_conversion import convert_quote
from standfast.quote_lifecycle import (
    accept_quote,
    expire_quote,
    expire_quotes,
    reject_quote,
    send_quote,
)
from standfast.quotes import (
    add_quote_line,
    create_quote,
    get_quote,
    list_quotes,
)
from standfast.store import Database

VALID_UNTIL = date(2026, 2, 1)
START = date(2026, 2, 2)
END = date(2026, 2, 16)  # exactly two hire weeks


@pytest.fixture
def customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme Builders")["id"])


@pytest.fixture
def component(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board 225 mm",
        category="board",
        stock_total=500,
        weekly_hire_rate_cents=120,
        replacement_cost_cents=2500,
        weight_grams=12000,
    )


def make_quote(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "customer_id": customer_id,
        "valid_until": VALID_UNTIL,
        "hire_start_date": START,
        "hire_end_date": END,
    }
    kwargs.update(overrides)
    return create_quote(db, **kwargs)


def test_create_quote_reference_weeks_and_totals(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, deposit_cents=50000, tax_rate_basis_points=2000)
    assert quote["reference"] == "Q-000001"
    assert quote["status"] == "draft"
    assert quote["hire_weeks"] == 2
    assert quote["lines"] == []
    assert quote["subtotal_cents"] == 0
    assert quote["total_due_cents"] == 50000  # deposit on top of a zero total
    assert quote["customer_name"] == "Acme Builders"
    assert quote["design"] is None


def test_create_quote_one_week_minimum(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, hire_end_date=date(2026, 2, 4))
    assert quote["hire_weeks"] == 1


def test_create_quote_unknown_customer_and_site_mismatch(
    db: Database, actor: str, customer: int
) -> None:
    with pytest.raises(NotFoundError) as raised:
        make_quote(db, actor, 999)
    assert raised.value.code == "customer_not_found"
    other = int(create_customer(db, actor=actor, name="Other Ltd")["id"])
    site = create_site(db, actor=actor, customer_id=other, name="Depot")
    with pytest.raises(ValidationError) as raised:
        make_quote(db, actor, customer, site_id=int(site["id"]))
    assert raised.value.code == "site_customer_mismatch"


def test_create_quote_closed_customer_refused(db: Database, actor: str, customer: int) -> None:
    from standfast.catalogue import set_customer_status

    set_customer_status(db, actor=actor, customer_id=customer, status="closed")
    with pytest.raises(ConflictError) as raised:
        make_quote(db, actor, customer)
    assert raised.value.code == "customer_closed"


def test_get_and_list_quotes(db: Database, actor: str, customer: int) -> None:
    make_quote(db, actor, customer)
    make_quote(db, actor, customer, notes="Second")
    assert get_quote(db, 2)["notes"] == "Second"
    listed = list_quotes(db, customer_id=customer)
    assert [row["reference"] for row in listed] == ["Q-000001", "Q-000002"]
    assert listed[0]["line_count"] == 0
    assert list_quotes(db, status="sent") == []
    with pytest.raises(ValidationError):
        list_quotes(db, status="pending")
    with pytest.raises(NotFoundError) as raised:
        get_quote(db, 999)
    assert raised.value.code == "quote_not_found"


def test_add_component_line_defaults_rate_and_weeks(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote = make_quote(db, actor, customer)
    updated = add_quote_line(
        db, actor=actor, quote_id=int(quote["id"]), sku="board-225", quantity=90
    )
    line = updated["lines"][0]
    assert line["sku"] == "BOARD-225"
    assert line["description"] == "Scaffold board 225 mm"
    assert line["weekly_rate_cents"] == 120  # catalogue rate, snapshotted
    assert line["weeks"] == 2  # the quote's hire period
    assert line["amount_cents"] == 90 * 2 * 120
    assert updated["subtotal_cents"] == 21600
    assert updated["total_cents"] == 21600  # no tax configured


def test_add_manual_labour_and_transport_lines(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, deposit_cents=10000, tax_rate_basis_points=2000)
    quote_id = int(quote["id"])
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="erection",
        description="Erect scaffold, 2 crew",
        quantity=1,
        weekly_rate_cents=80000,
    )
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="transport",
        description="Delivery and collection",
        quantity=2,
        weekly_rate_cents=15000,
    )
    updated = add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="dismantle",
        description="Dismantle scaffold",
        quantity=1,
        weekly_rate_cents=48000,
    )
    # One-off lines price at weeks=1: 80000 + 2*15000 + 48000.
    assert updated["subtotal_cents"] == 158000
    assert updated["tax_cents"] == 31600  # 20% on the subtotal
    assert updated["total_cents"] == 189600
    assert updated["total_due_cents"] == 199600  # plus deposit held
    assert all(line["weeks"] == 1 for line in updated["lines"])
    assert all(line["component_id"] is None for line in updated["lines"])


def test_tax_rounds_half_up_on_subtotal_not_per_line(
    db: Database, actor: str, customer: int
) -> None:
    # 20% of 3 cents is 0.6 -> 1 cent; split as 1+2 the tax is the same.
    quote = make_quote(db, actor, customer, tax_rate_basis_points=2000)
    quote_id = int(quote["id"])
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="manual",
        description="Odd cent",
        quantity=1,
        weekly_rate_cents=1,
    )
    updated = add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="manual",
        description="Two cents",
        quantity=1,
        weekly_rate_cents=2,
    )
    assert updated["subtotal_cents"] == 3
    assert updated["tax_cents"] == 1


def test_remove_quote_line_recomputes_totals(
    db: Database, actor: str, customer: int, component: None
) -> None:
    from standfast.quotes import remove_quote_line

    quote = make_quote(db, actor, customer)
    quote_id = int(quote["id"])
    updated = add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=10)
    line_id = int(updated["lines"][0]["id"])
    removed = remove_quote_line(db, actor=actor, quote_id=quote_id, line_id=line_id)
    assert removed["lines"] == []
    assert removed["subtotal_cents"] == 0
    with pytest.raises(NotFoundError) as raised:
        remove_quote_line(db, actor=actor, quote_id=quote_id, line_id=line_id)
    assert raised.value.code == "quote_line_not_found"


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"kind": "component", "quantity": 1}, "quote_line_sku_required"),
        (
            {
                "kind": "transport",
                "sku": "BOARD-225",
                "description": "x",
                "quantity": 1,
                "weekly_rate_cents": 100,
            },
            "quote_line_sku_not_allowed",
        ),
        (
            {"kind": "erection", "quantity": 1, "weekly_rate_cents": 100},
            "quote_line_description_required",
        ),
        ({"kind": "erection", "description": "x", "quantity": 1}, "quote_line_rate_required"),
        ({"kind": "rental", "quantity": 1}, "quote_line_kind_invalid"),
        (
            {"kind": "manual", "description": "x", "quantity": 0, "weekly_rate_cents": 1},
            "int_not_positive",
        ),
    ],
)
def test_add_quote_line_validation(
    db: Database, actor: str, customer: int, kwargs: dict, code: str
) -> None:
    quote = make_quote(db, actor, customer)
    with pytest.raises(ValidationError) as raised:
        add_quote_line(db, actor=actor, quote_id=int(quote["id"]), **kwargs)
    assert raised.value.code == code


def test_add_quote_line_unknown_and_retired_component(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote = make_quote(db, actor, customer)
    quote_id = int(quote["id"])
    with pytest.raises(NotFoundError) as raised:
        add_quote_line(db, actor=actor, quote_id=quote_id, sku="NOPE-1", quantity=1)
    assert raised.value.code == "component_not_found"
    with db.transaction() as conn:
        conn.execute("UPDATE components SET status = 'retired' WHERE sku = 'BOARD-225'")
    with pytest.raises(ConflictError) as raised:
        add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=1)
    assert raised.value.code == "component_retired"


def priced_quote(db: Database, actor: str, customer: int) -> int:
    quote = make_quote(db, actor, customer)
    quote_id = int(quote["id"])
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="erection",
        description="Erect scaffold",
        quantity=1,
        weekly_rate_cents=80000,
    )
    return quote_id


def test_send_accept_happy_path(db: Database, actor: str, customer: int) -> None:
    quote_id = priced_quote(db, actor, customer)
    sent = send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    assert sent["status"] == "sent"
    assert sent["sent_on"] == "2026-01-20"
    accepted = accept_quote(db, actor=actor, quote_id=quote_id, accepted_on=VALID_UNTIL)
    assert accepted["status"] == "accepted"  # on valid_until is in time
    assert accepted["accepted_on"] == VALID_UNTIL.isoformat()


def test_send_requires_lines_and_draft_status(db: Database, actor: str, customer: int) -> None:
    empty = make_quote(db, actor, customer)
    with pytest.raises(ValidationError) as raised:
        send_quote(db, actor=actor, quote_id=int(empty["id"]), sent_on=date(2026, 1, 20))
    assert raised.value.code == "quote_no_lines"
    quote_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    with pytest.raises(StateError) as raised:
        send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 21))
    assert raised.value.code == "quote_transition_invalid"
    assert raised.value.exit_code == 1


def test_lines_lock_once_sent(db: Database, actor: str, customer: int) -> None:
    quote_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    with pytest.raises(StateError) as raised:
        add_quote_line(
            db,
            actor=actor,
            quote_id=quote_id,
            kind="manual",
            description="Late extra",
            quantity=1,
            weekly_rate_cents=100,
        )
    assert raised.value.code == "quote_lines_locked"


def test_reject_draft_and_sent(db: Database, actor: str, customer: int) -> None:
    draft_id = priced_quote(db, actor, customer)
    assert reject_quote(db, actor=actor, quote_id=draft_id)["status"] == "rejected"
    sent_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=sent_id, sent_on=date(2026, 1, 20))
    rejected = reject_quote(db, actor=actor, quote_id=sent_id, rejected_on=date(2026, 1, 25))
    assert rejected["status"] == "rejected"
    with pytest.raises(StateError):
        reject_quote(db, actor=actor, quote_id=sent_id)


def test_expire_after_validity_only(db: Database, actor: str, customer: int) -> None:
    quote_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    with pytest.raises(StateError) as raised:
        expire_quote(db, actor=actor, quote_id=quote_id, as_of=VALID_UNTIL)
    assert raised.value.code == "quote_not_expired"
    expired = expire_quote(db, actor=actor, quote_id=quote_id, as_of=date(2026, 2, 2))
    assert expired["status"] == "expired"
    assert expired["expired_on"] == "2026-02-02"
    with pytest.raises(StateError):
        expire_quote(db, actor=actor, quote_id=quote_id, as_of=date(2026, 2, 3))


def test_acceptance_after_validity_refused_even_before_expiry(
    db: Database, actor: str, customer: int
) -> None:
    quote_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    with pytest.raises(StateError) as raised:
        accept_quote(db, actor=actor, quote_id=quote_id, accepted_on=date(2026, 2, 2))
    assert raised.value.code == "quote_expired"
    # The quote is still sent; expiry remains an explicit transition.
    assert get_quote(db, quote_id)["status"] == "sent"


def test_send_after_validity_refused(db: Database, actor: str, customer: int) -> None:
    quote_id = priced_quote(db, actor, customer)
    with pytest.raises(StateError) as raised:
        send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 2, 2))
    assert raised.value.code == "quote_expired"


def test_expire_sweep_only_lapsed_open_quotes(db: Database, actor: str, customer: int) -> None:
    lapsed_draft = priced_quote(db, actor, customer)
    lapsed_sent = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=lapsed_sent, sent_on=date(2026, 1, 20))
    accepted_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=accepted_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=accepted_id, accepted_on=date(2026, 1, 25))
    fresh = make_quote(db, actor, customer, valid_until=date(2026, 3, 1))
    expired = expire_quotes(db, actor=actor, as_of=date(2026, 2, 2))
    assert [row["id"] for row in expired] == [lapsed_draft, lapsed_sent]
    assert get_quote(db, accepted_id)["status"] == "accepted"
    assert get_quote(db, int(fresh["id"]))["status"] == "draft"
    assert expire_quotes(db, actor=actor, as_of=date(2026, 2, 3)) == []


def accepted_quote(db: Database, actor: str, customer: int) -> int:
    quote = make_quote(db, actor, customer, deposit_cents=25000, tax_rate_basis_points=2000)
    quote_id = int(quote["id"])
    add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=90)
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="erection",
        description="Erect scaffold",
        quantity=1,
        weekly_rate_cents=80000,
    )
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=quote_id, accepted_on=date(2026, 1, 25))
    return quote_id


def test_convert_accepted_quote_creates_draft_hire(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote_id = accepted_quote(db, actor, customer)
    converted = convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 26))
    assert converted["status"] == "converted"
    assert converted["converted_hire_reference"] == "SF-000001"
    hire = converted["hire"]
    assert hire["status"] == "draft"  # reserving still checks stock and credit
    assert hire["customer_id"] == customer
    assert hire["start_date"] == START.isoformat()
    assert hire["expected_end_date"] == END.isoformat()
    assert hire["deposit_cents"] == 25000
    assert hire["notes"] == "Converted from quote Q-000001"
    # Only the component line becomes a hire line; erection stays on the quote.
    assert [
        (line["sku"], line["quantity"], line["weekly_rate_cents"]) for line in hire["lines"]
    ] == [("BOARD-225", 90, 120)]
    assert len(converted["lines"]) == 2


def test_double_convert_refused(db: Database, actor: str, customer: int, component: None) -> None:
    quote_id = accepted_quote(db, actor, customer)
    convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 26))
    with pytest.raises(StateError) as raised:
        convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 27))
    assert raised.value.code == "quote_transition_invalid"


def test_convert_rolls_back_when_component_retired_after_acceptance(
    db: Database, actor: str, customer: int, component: None
) -> None:
    from standfast.analytics.core import audit_trail
    from standfast.hires import list_hires

    quote_id = accepted_quote(db, actor, customer)
    with db.transaction() as conn:
        conn.execute("UPDATE components SET status = 'retired' WHERE sku = 'BOARD-225'")
    with pytest.raises(ConflictError) as raised:
        convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 26))
    assert raised.value.code == "component_retired"
    # Atomic: no hire was left behind and the quote is still accepted.
    assert list_hires(db) == []
    quote = get_quote(db, quote_id)
    assert quote["status"] == "accepted"
    assert quote["converted_hire_id"] is None
    actions = [row["action"] for row in audit_trail(db, entity_type="quote")]
    assert "quote.convert" not in actions


def test_convert_aggregates_duplicate_component_lines(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote = make_quote(db, actor, customer)
    quote_id = int(quote["id"])
    add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=40)
    add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=50)
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=quote_id, accepted_on=date(2026, 1, 25))
    converted = convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 26))
    assert converted["hire"]["lines"][0]["quantity"] == 90


def test_convert_refuses_rate_conflict_and_weeks_mismatch(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote = make_quote(db, actor, customer)
    quote_id = int(quote["id"])
    add_quote_line(db, actor=actor, quote_id=quote_id, sku="BOARD-225", quantity=40)
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        sku="BOARD-225",
        quantity=50,
        weekly_rate_cents=999,
    )
    send_quote(db, actor=actor, quote_id=quote_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=quote_id, accepted_on=date(2026, 1, 25))
    with pytest.raises(ConflictError) as raised:
        convert_quote(db, actor=actor, quote_id=quote_id, converted_on=date(2026, 1, 26))
    assert raised.value.code == "quote_conversion_rate_conflict"

    other = make_quote(db, actor, customer)
    other_id = int(other["id"])
    add_quote_line(db, actor=actor, quote_id=other_id, sku="BOARD-225", quantity=10, weeks=1)
    send_quote(db, actor=actor, quote_id=other_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=other_id, accepted_on=date(2026, 1, 25))
    with pytest.raises(ConflictError) as raised:
        convert_quote(db, actor=actor, quote_id=other_id, converted_on=date(2026, 1, 26))
    assert raised.value.code == "quote_conversion_weeks_mismatch"


def test_convert_requires_accepted_status_and_component_lines(
    db: Database, actor: str, customer: int
) -> None:
    draft_id = priced_quote(db, actor, customer)  # erection line only
    with pytest.raises(StateError):
        convert_quote(db, actor=actor, quote_id=draft_id)
    send_quote(db, actor=actor, quote_id=draft_id, sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=draft_id, accepted_on=date(2026, 1, 25))
    with pytest.raises(ValidationError) as raised:
        convert_quote(db, actor=actor, quote_id=draft_id, converted_on=date(2026, 1, 26))
    assert raised.value.code == "quote_no_component_lines"


def test_conversion_report_rates_and_values(
    db: Database, actor: str, customer: int, component: None
) -> None:
    from standfast.quote_conversion import conversion_report

    assert conversion_report(db)["acceptance_rate_percent"] is None
    # One converted, one accepted, one rejected, one expired, one draft.
    converted_id = accepted_quote(db, actor, customer)
    convert_quote(db, actor=actor, quote_id=converted_id, converted_on=date(2026, 1, 26))
    accepted_quote(db, actor, customer)
    rejected_id = priced_quote(db, actor, customer)
    send_quote(db, actor=actor, quote_id=rejected_id, sent_on=date(2026, 1, 20))
    reject_quote(db, actor=actor, quote_id=rejected_id, rejected_on=date(2026, 1, 22))
    expired_id = priced_quote(db, actor, customer)
    expire_quote(db, actor=actor, quote_id=expired_id, as_of=date(2026, 2, 2))
    priced_quote(db, actor, customer)  # still draft, undecided

    report = conversion_report(db)
    assert report["quotes_total"] == 5
    assert report["by_status"] == {
        "draft": 1,
        "sent": 0,
        "accepted": 1,
        "rejected": 1,
        "expired": 1,
        "converted": 1,
    }
    assert report["decided"] == 4
    assert report["acceptance_rate_percent"] == 50.0  # 2 of 4 decided
    assert report["conversion_rate_percent"] == 50.0  # 1 of 2 accepted
    # Accepted quotes: boards 90x2x120 + erection 80000 = 101600, +20% tax.
    assert report["accepted_value_cents"] == 2 * 121920
    assert report["converted_value_cents"] == 121920

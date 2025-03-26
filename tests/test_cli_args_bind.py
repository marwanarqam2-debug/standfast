"""bind(): money and date parsing stated once."""

from __future__ import annotations

from types import SimpleNamespace

from standfast.cli_args import bind, optional_money


def test_optional_money() -> None:
    assert optional_money(None, "deposit") is None
    assert optional_money("12.34", "deposit") == 1234


def test_bind_money_and_rename() -> None:
    def service(db, *, actor, deposit_cents, weekly_rate_cents=None):
        return (actor, deposit_cents, weekly_rate_cents)

    handler = bind(
        service,
        money=("deposit_cents",),
        optional_money_params=("weekly_rate_cents",),
        rename={"deposit_cents": "deposit", "weekly_rate_cents": "weekly_rate"},
    )
    args = SimpleNamespace(deposit="10.00", weekly_rate=None)
    assert handler(None, args, lambda a: "sam") == ("sam", 1000, None)
    args = SimpleNamespace(deposit="0.01", weekly_rate="2.50")
    assert handler(None, args, lambda a: "sam") == ("sam", 1, 250)


def test_bind_datetimes() -> None:
    def service(db, *, entered_at, from_at=None):
        return (entered_at, from_at)

    handler = bind(
        service,
        now_datetimes=("entered_at",),
        datetimes=("from_at",),
        rename={"entered_at": "at"},
    )
    args = SimpleNamespace(at="2026-12-20T08:30", from_at=None)
    entered, from_at = handler(None, args, lambda a: "sam")
    assert entered.isoformat() == "2026-12-20T08:30:00"
    assert from_at is None

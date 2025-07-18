"""cli_args.bind: parameter-name binding rules."""

from __future__ import annotations

import argparse
from datetime import date

import pytest

from standfast.cli_args import bind


def _args(**kwargs: object) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


def test_bind_actor_dates_rename_consts_defaults() -> None:
    def func(db, *, actor, title, due_on, starts_on, owner="ops", kind="insurance"):
        return db, actor, title, due_on, starts_on, owner, kind

    handler = bind(
        func,
        dates=("due_on",),
        required_dates=("starts_on",),
        rename={"title": "name"},
        consts={"kind": "maintenance"},
    )
    result = handler(
        "db",
        _args(name="Plant", due_on=None, starts_on="2027-01-01"),
        lambda args: "sam",
    )
    assert result == ("db", "sam", "Plant", None, date(2027, 1, 1), "ops", "maintenance")


def test_bind_missing_parameter_is_loud() -> None:
    def func(db, *, needed):
        return needed

    with pytest.raises(AttributeError, match="needed"):
        bind(func)("db", _args(), lambda args: "sam")


def test_bind_today_dates_default_to_today() -> None:
    def func(db, *, as_of):
        return as_of

    handler = bind(func, today_dates=("as_of",))
    assert handler("db", _args(as_of=None), lambda args: "sam") == date.today()
    assert handler("db", _args(as_of="2027-03-01"), lambda args: "sam") == date(2027, 3, 1)


def test_bind_transforms_year_start_and_no_db() -> None:
    def func(*, lines, date_from):
        return lines, date_from

    handler = bind(
        func,
        pass_db=False,
        year_start_dates=("date_from",),
        transforms={"lines": lambda values: [v.upper() for v in values]},
        rename={"lines": "line"},
    )
    lines, date_from = handler("db", _args(line=["a:1"], date_from=None), lambda a: "sam")
    assert lines == ["A:1"]
    assert date_from == date(date.today().year, 1, 1)
    _, explicit = handler("db", _args(line=[], date_from="2027-02-01"), lambda a: "sam")
    assert explicit == date(2027, 2, 1)


def test_bind_db_transforms() -> None:
    def func(db, *, tariff, title):
        return db, tariff, title

    handler = bind(func, db_transforms={"tariff": lambda db, args: f"{db}:{args.title}"})
    assert handler("db", _args(title="x"), lambda a: "sam") == ("db", "db:x", "x")

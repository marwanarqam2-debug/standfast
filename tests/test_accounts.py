"""Chart of accounts: standard install, add, archive guards."""

from __future__ import annotations

import pytest

from standfast.accounts import (
    STANDARD_ACCOUNTS,
    add_account,
    archive_account,
    install_standard_accounts,
    list_accounts,
)
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database


def test_install_standard_is_idempotent(db: Database) -> None:
    first = install_standard_accounts(db, actor="sam")
    assert len(first["installed"]) == len(STANDARD_ACCOUNTS)
    second = install_standard_accounts(db, actor="sam")
    assert second["installed"] == []
    assert len(second["present"]) == len(STANDARD_ACCOUNTS)
    assert len(list_accounts(db)) == len(STANDARD_ACCOUNTS)


def test_install_never_overwrites_code_clash(db: Database) -> None:
    add_account(
        db,
        actor="sam",
        code="1000",
        name="Petty cash drawer",
        account_type="asset",
        normal_balance="debit",
    )
    result = install_standard_accounts(db, actor="sam")
    assert "cash" in result["present"]
    names = {row["code"]: row["name"] for row in list_accounts(db)}
    assert names["1000"] == "Petty cash drawer"


def test_add_account_validation(db: Database) -> None:
    with pytest.raises(ValidationError):
        add_account(
            db,
            actor="sam",
            code="!!",
            name="X",
            account_type="asset",
            normal_balance="debit",
        )
    with pytest.raises(ValidationError):
        add_account(
            db,
            actor="sam",
            code="9000",
            name="X",
            account_type="banana",
            normal_balance="debit",
        )
    row = add_account(
        db,
        actor="sam",
        code="9000",
        name="Sundry",
        account_type="expense",
        normal_balance="debit",
    )
    assert row["system_key"] is None
    with pytest.raises(ConflictError):
        add_account(
            db,
            actor="sam",
            code="9000",
            name="Again",
            account_type="expense",
            normal_balance="debit",
        )


def test_archive_guards(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    cash = next(r for r in list_accounts(db) if r["system_key"] == "cash")
    with pytest.raises(StateError):
        archive_account(db, actor="sam", account_id=int(cash["id"]))
    extra = add_account(
        db,
        actor="sam",
        code="9000",
        name="Sundry",
        account_type="expense",
        normal_balance="debit",
    )
    archived = archive_account(db, actor="sam", account_id=int(extra["id"]))
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        archive_account(db, actor="sam", account_id=int(extra["id"]))
    assert len(list_accounts(db, status="archived")) == 1
    assert len(list_accounts(db, account_type="asset")) == 5

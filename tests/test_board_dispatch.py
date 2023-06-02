"""Day board dispatch and site sections."""

from __future__ import annotations

from datetime import date

from tests.test_dispatch import DAY
from tests.test_dispatch import seed as dispatch_seed
from tests.test_site_ops import seed as site_seed

from standfast.board import day_board
from standfast.dispatch import confirm_route, plan_route
from standfast.site_access import issue_access_item, register_access_item
from standfast.site_ops import record_induction
from standfast.site_snags import raise_snag
from standfast.store import Database


def test_board_shows_route_and_site_warnings(db: Database, actor: str) -> None:
    ids = dispatch_seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=ids["vehicle_id"],
    )
    confirm_route(db, actor=actor, route_id=int(route["id"]))
    board = day_board(db, on_date=DAY)
    assert board["counts"]["routes"] == 1
    assert board["routes"][0]["reference"] == route["reference"]
    for section in ("snags_overdue", "inductions_expiring", "access_overdue"):
        assert board["counts"][section] == len(board[section])


def test_board_counts_overdue_snag_access_and_expiring_induction(db: Database, actor: str) -> None:
    ids = site_seed(db, actor)
    raise_snag(
        db,
        actor=actor,
        hire_id=ids["hire_id"],
        title="Toe board missing",
        raised_on=date(2026, 2, 20),
        due_on=date(2026, 2, 27),
    )
    item = register_access_item(
        db, actor=actor, site_id=ids["site_id"], kind="key", label="Gate key"
    )
    issue_access_item(
        db,
        actor=actor,
        item_id=int(item["id"]),
        member_id=ids["members"][0],
        issued_on=date(2026, 2, 20),
        due_back_on=date(2026, 2, 27),
    )
    record_induction(
        db,
        actor=actor,
        site_id=ids["site_id"],
        member_id=ids["members"][0],
        inducted_on=date(2025, 3, 10),
        expires_on=date(2026, 3, 10),
        inducted_by="Site manager",
    )
    board = day_board(db, on_date=DAY)
    assert board["counts"]["snags_overdue"] == 1
    assert board["counts"]["access_overdue"] == 1
    assert board["counts"]["inductions_expiring"] == 1

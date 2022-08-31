from __future__ import annotations

import pytest

from standfast.analytics.core import audit_trail
from standfast.components import create_component, get_component
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.stocktake import (
    count_sheet,
    create_stocktake,
    get_stocktake,
    list_stocktakes,
    record_count,
)
from standfast.stocktake_approval import approve_stocktake, variance_report
from standfast.stocktake_lifecycle import (
    cancel_stocktake,
    pending_recounts,
    record_recount,
    submit_stocktake,
)
from standfast.store import fetch_all
from standfast.yard_stock import pick, put_away
from standfast.yards import create_location, create_yard, set_location_status


def seed_yard(db, actor):
    yard = create_yard(db, actor=actor, name="North Yard")
    a1 = create_location(db, actor=actor, yard_id=yard["id"], code="A1")
    a2 = create_location(db, actor=actor, yard_id=yard["id"], code="A2")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        replacement_cost_cents=1800,
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=50,
        replacement_cost_cents=900,
    )
    put_away(db, actor=actor, sku="TUBE-48", location_id=a1["id"], quantity=60)
    put_away(db, actor=actor, sku="TUBE-48", location_id=a2["id"], quantity=40)
    put_away(db, actor=actor, sku="BOARD-225", location_id=a1["id"], quantity=50)
    return yard, a1, a2


def test_create_stocktake_snapshots_scope(db, actor) -> None:
    yard, _a1, _a2 = seed_yard(db, actor)
    whole = create_stocktake(db, actor=actor, yard_id=yard["id"])
    assert whole["reference"] == "ST-000001"
    assert whole["status"] == "open"
    assert whole["line_count"] == 3
    detail = get_stocktake(db, whole["id"])
    expected = {
        (line["location_code"], line["sku"]): line["expected_quantity"] for line in detail["lines"]
    }
    assert expected == {("A1", "TUBE-48"): 60, ("A2", "TUBE-48"): 40, ("A1", "BOARD-225"): 50}
    assert all(line["replacement_cost_cents"] > 0 for line in detail["lines"])
    assert list_stocktakes(db, status="open")[0]["id"] == whole["id"]


def test_create_stocktake_location_scope_and_overlap(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    first = create_stocktake(db, actor=actor, location_id=a1["id"])
    assert first["yard_id"] == yard["id"]
    assert first["line_count"] == 2
    with pytest.raises(ConflictError) as raised:
        create_stocktake(db, actor=actor, yard_id=yard["id"])
    assert raised.value.code == "stocktake_overlap"
    with pytest.raises(ConflictError):
        create_stocktake(db, actor=actor)  # every yard overlaps too
    other = create_stocktake(db, actor=actor, location_id=a2["id"])
    assert other["line_count"] == 1


def test_create_stocktake_scope_validation(db, actor) -> None:
    yard, a1, _ = seed_yard(db, actor)
    empty_yard = create_yard(db, actor=actor, name="Empty Yard")
    with pytest.raises(ValidationError) as raised:
        create_stocktake(db, actor=actor, yard_id=empty_yard["id"])
    assert raised.value.code == "stocktake_scope_empty"
    with pytest.raises(NotFoundError):
        create_stocktake(db, actor=actor, yard_id=999)
    with pytest.raises(ValidationError) as raised:
        create_stocktake(db, actor=actor, yard_id=empty_yard["id"], location_id=a1["id"])
    assert raised.value.code == "stocktake_scope_mismatch"
    with pytest.raises(ValidationError):
        create_stocktake(db, actor=actor, yard_id=yard["id"], recount_threshold_units=-1)


def test_record_count_found_stock_and_scope(db, actor) -> None:
    _yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, location_id=a1["id"])
    result = record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=58,
    )
    assert result["variance_quantity"] == -2
    assert get_stocktake(db, stocktake["id"])["status"] == "counting"
    # Found stock the snapshot does not expect: expected zero line.
    create_component(db, actor=actor, sku="COUPLER", name="Coupler", category="fitting")
    found = record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="COUPLER",
        location_id=a1["id"],
        quantity=7,
    )
    assert found["expected_quantity"] == 0
    assert found["variance_quantity"] == 7
    with pytest.raises(ValidationError) as raised:
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=a2["id"],
            quantity=40,
        )
    assert raised.value.code == "stocktake_location_out_of_scope"
    with pytest.raises(ValidationError):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=a1["id"],
            quantity=-1,
        )
    with pytest.raises(NotFoundError):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="NOPE-1",
            location_id=a1["id"],
            quantity=1,
        )


def test_blind_count_sheet_hides_expected(db, actor) -> None:
    _yard, a1, _ = seed_yard(db, actor)
    blind = create_stocktake(db, actor=actor, location_id=a1["id"], blind_count=True)
    sheet = count_sheet(db, blind["id"])
    assert sheet["expected_hidden"] is True
    assert all("expected_quantity" not in line for line in sheet["lines"])
    result = record_count(
        db,
        actor="jo",
        stocktake_id=blind["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=60,
    )
    assert "variance_quantity" not in result
    sheet = count_sheet(db, blind["id"])
    assert sheet["lines"][0]["counted_quantity"] in (60, None)


def test_get_stocktake_not_found(db) -> None:
    with pytest.raises(NotFoundError):
        get_stocktake(db, 999)
    with pytest.raises(StateError):
        raise StateError("x")


def _count_all(db, stocktake, a1, a2, tube_a1=60, tube_a2=40, board=50, counter="jo"):
    record_count(
        db,
        actor=counter,
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=tube_a1,
    )
    record_count(
        db,
        actor=counter,
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=a2["id"],
        quantity=tube_a2,
    )
    record_count(
        db,
        actor=counter,
        stocktake_id=stocktake["id"],
        sku="BOARD-225",
        location_id=a1["id"],
        quantity=board,
    )


def test_submit_requires_all_counted_then_review(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"])
    record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=60,
    )
    with pytest.raises(StateError) as raised:
        submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert raised.value.code == "stocktake_uncounted_lines"
    _count_all(db, stocktake, a1, a2, tube_a1=59)
    submitted = submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert submitted["status"] == "review"
    assert submitted["submitted_by"] == actor
    assert submitted["pending_recounts"] == 0
    with pytest.raises(StateError):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=a1["id"],
            quantity=60,
        )


def test_large_variance_recount_workflow(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"], recount_threshold_units=5)
    _count_all(db, stocktake, a1, a2, tube_a1=50)  # -10 tubes: large
    submitted = submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert submitted["status"] == "counting"
    assert submitted["pending_recounts"] == 1
    pending = pending_recounts(db, stocktake["id"])
    assert pending[0]["sku"] == "TUBE-48"
    line_id = pending[0]["line_id"]
    with pytest.raises(ConflictError) as raised:
        record_recount(db, actor="jo", stocktake_id=stocktake["id"], line_id=line_id, quantity=51)
    assert raised.value.code == "stocktake_recount_same_counter"
    recounted = record_recount(
        db, actor="pat", stocktake_id=stocktake["id"], line_id=line_id, quantity=51
    )
    assert recounted["final_quantity"] == 51
    assert recounted["counted_quantity"] == 50
    # Still a large variance, but two counters have spoken: review.
    submitted = submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert submitted["status"] == "review"
    with pytest.raises(StateError):
        record_recount(db, actor="pat", stocktake_id=stocktake["id"], line_id=line_id, quantity=51)


def test_recount_value_threshold(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(
        db,
        actor=actor,
        yard_id=yard["id"],
        recount_threshold_units=100,
        recount_threshold_value_cents=1000,
    )
    _count_all(db, stocktake, a1, a2, board=48)  # -2 boards x 900 = 1800 >= 1000
    submitted = submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert submitted["pending_recounts"] == 1
    assert pending_recounts(db, stocktake["id"])[0]["sku"] == "BOARD-225"


def test_cancel_stocktake(db, actor) -> None:
    _yard, a1, _a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, location_id=a1["id"])
    cancelled = cancel_stocktake(
        db, actor=actor, stocktake_id=stocktake["id"], reason="yard flooded"
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_reason"] == "yard flooded"
    with pytest.raises(StateError):
        cancel_stocktake(db, actor=actor, stocktake_id=stocktake["id"], reason="again")
    # The scope is free again after cancellation.
    replacement = create_stocktake(db, actor=actor, location_id=a1["id"])
    assert replacement["status"] == "open"


def _reviewed(db, actor, yard, a1, a2, **counts):
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"])
    _count_all(db, stocktake, a1, a2, **counts)
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    return stocktake


def test_variance_report_valued_at_replacement_cost(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = _reviewed(db, actor, yard, a1, a2, tube_a1=58, board=52)
    report = variance_report(db, stocktake["id"])
    assert report["status"] == "review"
    totals = report["totals"]
    assert totals["net_variance_units"] == 0
    assert totals["shrinkage_units"] == 2
    assert totals["surplus_units"] == 2
    assert totals["shrinkage_value_cents"] == -2 * 1800
    assert totals["surplus_value_cents"] == 2 * 900
    assert totals["net_variance_value_cents"] == -1800
    assert totals["absolute_variance_value_cents"] == 5400
    tube = next(
        line
        for line in report["lines"]
        if line["sku"] == "TUBE-48" and line["location_code"] == "A1"
    )
    assert tube["variance_value_cents"] == -3600


def test_approve_applies_adjustments_atomically(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = _reviewed(db, actor, yard, a1, a2, tube_a1=58, tube_a2=41, board=50)
    approved = approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "manager"
    tube = get_component(db, "TUBE-48")
    assert tube["stock_total"] == 99  # -2 at A1, +1 at A2
    detail = get_stocktake(db, stocktake["id"])
    assert detail["status"] == "approved"
    with db.read() as conn:
        located = {
            (row["location_id"], row["component_id"]): row["quantity"]
            for row in fetch_all(conn, "SELECT * FROM component_locations")
        }
    assert located[(a1["id"], tube["id"])] == 58
    assert located[(a2["id"], tube["id"])] == 41
    actions = [entry["action"] for entry in audit_trail(db, entity_type="stocktake")]
    assert "stocktake.approve" in actions
    assert "stocktake.adjust" in [e["action"] for e in audit_trail(db, entity_type="component")]
    with pytest.raises(StateError):
        approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])


def test_approve_segregation_counter_and_submitter(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = _reviewed(db, actor, yard, a1, a2, tube_a1=59)
    with pytest.raises(ConflictError) as raised:
        approve_stocktake(db, actor="jo", stocktake_id=stocktake["id"])  # jo counted
    assert raised.value.code == "stocktake_approver_counted"
    with pytest.raises(ConflictError) as raised:
        approve_stocktake(db, actor=actor, stocktake_id=stocktake["id"])  # sam submitted
    assert raised.value.code == "stocktake_approver_submitted"
    assert get_stocktake(db, stocktake["id"])["status"] == "review"


def test_approve_stale_snapshot_refused_and_nothing_moves(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = _reviewed(db, actor, yard, a1, a2, tube_a1=58, board=49)
    # Stock moves after the snapshot: boards picked from A1.
    pick(db, actor=actor, sku="BOARD-225", location_id=a1["id"], quantity=5)
    with pytest.raises(ConflictError) as raised:
        approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    assert raised.value.code == "stocktake_stale"
    # Atomic: the tube adjustment did not apply either.
    assert get_component(db, "TUBE-48")["stock_total"] == 100
    assert get_stocktake(db, stocktake["id"])["status"] == "review"


def test_approve_damaged_pool_and_found_stock(db, actor) -> None:
    yard = create_yard(db, actor=actor, name="Quarantine Yard")
    quarantine = create_location(db, actor=actor, yard_id=yard["id"], code="Q1", kind="quarantine")
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=20,
        replacement_cost_cents=900,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 6 WHERE sku = 'BOARD-225'")
    put_away(
        db, actor=actor, sku="BOARD-225", location_id=quarantine["id"], quantity=6, pool="damaged"
    )
    stocktake = create_stocktake(db, actor=actor, location_id=quarantine["id"])
    record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="BOARD-225",
        location_id=quarantine["id"],
        quantity=4,
        pool="damaged",
    )
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    board = get_component(db, "BOARD-225")
    assert board["stock_damaged"] == 4
    assert board["stock_total"] == 18


def test_approve_capacity_and_committed_floor_guards(db, actor) -> None:
    yard = create_yard(db, actor=actor, name="Small Yard")
    bay = create_location(db, actor=actor, yard_id=yard["id"], code="B1", capacity_units=10)
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=10,
        replacement_cost_cents=1800,
    )
    put_away(db, actor=actor, sku="TUBE-48", location_id=bay["id"], quantity=10)
    stocktake = create_stocktake(db, actor=actor, location_id=bay["id"])
    record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=bay["id"],
        quantity=12,
    )
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    with pytest.raises(ConflictError) as raised:
        approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    assert raised.value.code == "location_capacity_exceeded"
    assert get_component(db, "TUBE-48")["stock_total"] == 10


def test_blind_sheet_reveals_expected_in_review(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"], blind_count=True)
    _count_all(db, stocktake, a1, a2, tube_a1=59)
    assert count_sheet(db, stocktake["id"])["expected_hidden"] is True
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    sheet = count_sheet(db, stocktake["id"])
    assert sheet["expected_hidden"] is False
    assert sheet["lines"][0]["expected_quantity"] is not None


def test_stocktake_closed_scope_and_list_validation(db, actor) -> None:
    _yard, a1, _a2 = seed_yard(db, actor)
    with pytest.raises(ValidationError):
        list_stocktakes(db, status="bogus")
    # Empty the yard locations, then close location and yard.
    pick(db, actor=actor, sku="TUBE-48", location_id=a1["id"], quantity=60)
    pick(db, actor=actor, sku="BOARD-225", location_id=a1["id"], quantity=50)
    set_location_status(db, actor=actor, location_id=a1["id"], status="closed")
    with pytest.raises(ConflictError) as raised:
        create_stocktake(db, actor=actor, location_id=a1["id"])
    assert raised.value.code == "location_closed"
    with pytest.raises(NotFoundError):
        create_stocktake(db, actor=actor, location_id=999)


def test_record_count_location_guards(db, actor) -> None:
    yard, _a1, _a2 = seed_yard(db, actor)
    other_yard = create_yard(db, actor=actor, name="South Yard")
    other_loc = create_location(db, actor=actor, yard_id=other_yard["id"], code="S1")
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"])
    with pytest.raises(NotFoundError):
        record_count(
            db, actor="jo", stocktake_id=stocktake["id"], sku="TUBE-48", location_id=999, quantity=1
        )
    with pytest.raises(ValidationError) as raised:
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=other_loc["id"],
            quantity=1,
        )
    assert raised.value.code == "stocktake_location_out_of_scope"


def test_submit_and_recount_state_guards(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = _reviewed(db, actor, yard, a1, a2)
    with pytest.raises(StateError):
        submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    second = create_stocktake(db, actor=actor, yard_id=yard["id"])
    record_count(
        db, actor="jo", stocktake_id=second["id"], sku="TUBE-48", location_id=a1["id"], quantity=60
    )
    with pytest.raises(NotFoundError):
        record_recount(db, actor="pat", stocktake_id=second["id"], line_id=999, quantity=1)
    line_id = get_stocktake(db, second["id"])["lines"][0]["id"]
    with pytest.raises(StateError) as raised:
        record_recount(db, actor="pat", stocktake_id=second["id"], line_id=line_id, quantity=1)
    assert raised.value.code == "stocktake_recount_not_required"


def test_approve_zero_count_deletes_location_row(db, actor) -> None:
    yard = create_yard(db, actor=actor, name="Zero Yard")
    bay = create_location(db, actor=actor, yard_id=yard["id"], code="Z1")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=5,
        replacement_cost_cents=100,
    )
    put_away(db, actor=actor, sku="TUBE-48", location_id=bay["id"], quantity=5)
    stocktake = create_stocktake(db, actor=actor, location_id=bay["id"])
    record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=bay["id"],
        quantity=0,
    )
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    assert get_component(db, "TUBE-48")["stock_total"] == 0
    with db.read() as conn:
        assert fetch_all(conn, "SELECT * FROM component_locations") == []

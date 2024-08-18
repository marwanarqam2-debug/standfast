"""Edge cases: typed refusals on paths the happy-path tests miss.

Each case pins a stable error code for an input a caller can
really send -- unknown records, impossible quantities, malformed
API params -- so the refusal contract stays loud, never silent.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from standfast.accounts import install_standard_accounts
from standfast.api_params import ApiError, Params
from standfast.components import (
    adjust_stock,
    create_component,
    get_component,
    list_components,
    repair_stock,
    set_component_status,
    update_component,
)
from standfast.csv_table import parse_csv_table
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.journal_reports import account_ledger, export_journal_csv, trial_balance
from standfast.store import Database, status_counts, status_totals
from standfast.tagged_units import (
    list_tagged_units,
    register_tagged_range,
    register_tagged_unit,
    rename_tagged_unit,
    scan_tagged_unit,
)


def _component(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=10,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=5000,
    )


def test_api_params_refuse_malformed_values() -> None:
    with pytest.raises(ApiError):
        Params("not-an-object", ())
    params = Params(
        {"when": "2026-13-40T99:99", "opts": [1, 2], "flag": "yes", "day": "2026-02-30"},
        ("when", "opts", "flag", "day", "missing"),
    )
    with pytest.raises(ApiError):
        params.require_datetime("when")
    with pytest.raises(ApiError):
        params.optional_dict("opts")
    with pytest.raises(ApiError):
        params.optional_bool("flag")
    with pytest.raises(ApiError):
        params.optional_bool_or_none("flag")
    with pytest.raises(ApiError):
        params.require_date("day")
    assert params.optional_datetime("missing") is None
    assert params.optional_dict("missing") is None
    assert params.optional_bool_or_none("missing") is None
    good = Params({"when": "2026-01-01T08:30", "opts": {"a": 1}}, ("when", "opts"))
    assert good.require_datetime("when").hour == 8
    assert good.optional_datetime("when") is not None
    assert good.optional_dict("opts") == {"a": 1}


def test_csv_table_refuses_wider_rows() -> None:
    with pytest.raises(ValidationError) as raised:
        parse_csv_table(
            "a,b\n1,2,3\n",
            columns=("a", "b"),
            required=("a",),
            empty_code="test_empty",
            header_code="test_header",
            unknown_code="test_unknown",
            missing_code="test_missing",
            malformed_code="test_malformed",
            subject="test file",
        )
    assert raised.value.code == "test_malformed"


def test_tagged_unit_refusals(db: Database, actor: str) -> None:
    _component(db, actor)
    with pytest.raises(NotFoundError) as raised:
        register_tagged_unit(db, actor=actor, code="TAG-1", sku="NOPE-1")
    assert raised.value.code == "component_not_found"
    with pytest.raises(NotFoundError) as raised:
        register_tagged_unit(db, actor=actor, code="TAG-1", sku="BOARD-225", yard_location_id=99)
    assert raised.value.code == "location_not_found"
    unit = register_tagged_unit(db, actor=actor, code="TAG-1", sku="BOARD-225")
    with pytest.raises(ValidationError) as raised:
        list_tagged_units(db, status="bogus")
    assert raised.value.code == "status_invalid"
    with pytest.raises(ValidationError) as raised:
        scan_tagged_unit(db, actor=actor, unit_id=int(unit["id"]), event="out")
    assert raised.value.code == "scan_hire_required"
    with pytest.raises(NotFoundError) as raised:
        scan_tagged_unit(db, actor=actor, unit_id=int(unit["id"]), event="out", hire_id=99)
    assert raised.value.code == "hire_not_found"
    with pytest.raises(NotFoundError) as raised:
        scan_tagged_unit(db, actor=actor, unit_id=int(unit["id"]), event="in", yard_location_id=99)
    assert raised.value.code == "location_not_found"
    renamed = rename_tagged_unit(db, actor=actor, unit_id=int(unit["id"]), notes="checked")
    assert renamed["notes"] == "checked"
    with pytest.raises(ValidationError):
        register_tagged_range(
            db, actor=actor, sku="BOARD-225", code_prefix="TAG", start=-1, count=2
        )
    with pytest.raises(ValidationError):
        register_tagged_range(db, actor=actor, sku="BOARD-225", code_prefix="TAG", start=2, count=0)
    with pytest.raises(NotFoundError):
        register_tagged_range(db, actor=actor, sku="NOPE-1", code_prefix="TAG", start=2, count=1)


def test_component_refusals_and_updates(db: Database, actor: str) -> None:
    _component(db, actor)
    with pytest.raises(NotFoundError):
        get_component(db, "NOPE-1")
    with pytest.raises(ValidationError):
        list_components(db, category="bogus")
    with pytest.raises(NotFoundError):
        adjust_stock(db, actor=actor, sku="NOPE-1", delta=1, reason="count")
    with pytest.raises(ValidationError):
        repair_stock(db, actor=actor, sku="BOARD-225", quantity=0)
    with pytest.raises(NotFoundError):
        repair_stock(db, actor=actor, sku="NOPE-1", quantity=1)
    updated = update_component(
        db,
        actor=actor,
        sku="BOARD-225",
        replacement_cost_cents=6000,
        weight_grams=12000,
        reorder_point=3,
        expected_life_years=10,
    )
    assert updated["replacement_cost_cents"] == 6000
    assert updated["expected_life_years"] == 10
    with pytest.raises(ValidationError):
        update_component(db, actor=actor, sku="BOARD-225", expected_life_years=101)
    with pytest.raises(NotFoundError):
        update_component(db, actor=actor, sku="NOPE-1", weight_grams=1)
    with pytest.raises(ValidationError):
        set_component_status(db, actor=actor, sku="BOARD-225", status="bogus")
    retired = set_component_status(db, actor=actor, sku="BOARD-225", status="retired")
    assert retired["status"] == "retired"
    with pytest.raises(NotFoundError):
        set_component_status(db, actor=actor, sku="NOPE-1", status="retired")


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_journal_report_date_ranges(db: Database, actor: str, tmp_path: Path) -> None:
    install_standard_accounts(db, actor=actor)
    with pytest.raises(ValidationError) as raised:
        account_ledger(
            db, account_code="1000", date_from=date(2026, 2, 1), date_to=date(2026, 1, 1)
        )
    assert raised.value.code == "date_range_invalid"
    with pytest.raises(ValidationError):
        export_journal_csv(
            db,
            actor=actor,
            path=tmp_path / "journal.csv",
            date_from=date(2026, 2, 1),
            date_to=date(2026, 1, 1),
        )
    balance = trial_balance(db, as_of=date(2026, 12, 31))
    assert balance["balanced"] is True
    ledger = account_ledger(
        db, account_code="1000", date_from=date(2026, 1, 1), date_to=date(2026, 12, 31)
    )
    assert ledger["lines"] == []
    exported = export_journal_csv(
        db,
        actor=actor,
        path=tmp_path / "journal.csv",
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
    )
    assert exported["line_count"] == 0


def test_status_helpers_refuse_unallowlisted_identifiers(db: Database) -> None:
    with db.read() as conn:
        with pytest.raises(AssertionError):
            status_counts(conn, "sqlite_master", ("x",))
        with pytest.raises(AssertionError):
            status_counts(conn, "hires", ("x",), column="bogus")
        with pytest.raises(AssertionError):
            status_totals(conn, "sqlite_master", ("x",), amount_column="total_cents")
        with pytest.raises(AssertionError):
            status_totals(conn, "invoices", ("x",), amount_column="bogus")


def test_intake_parse_refusals() -> None:
    import json

    from standfast.intake_parse import parse_orders

    orders = parse_orders(json.dumps(["not-an-order", 42]), "json")
    assert [order.errors for order in orders] == [
        ["order must be an object"],
        ["order must be an object"],
    ]
    bad = {
        "idempotency_key": "x" * 201,
        "kind": "hire",
        "customer_name": 123,
        "start_date": "2026-02-01",
        "end_date": "2026-02-15",
        "lines": "not-a-list",
    }
    orders = parse_orders(json.dumps([bad]), "json")
    joined = " | ".join(orders[0].errors)
    assert "customer_name must be text" in joined
    assert "lines must be a non-empty list" in joined
    assert "idempotency_key must be at most 200 characters" in joined
    bad_line = {
        "idempotency_key": "EDI-2",
        "kind": "hire",
        "customer_id": 3,
        "start_date": "2026-02-01",
        "end_date": "2026-02-15",
        "lines": ["not-an-object", {"sku": "TUBE-48", "quantity": 1, "surprise": 1}],
    }
    orders = parse_orders(json.dumps([bad_line]), "json")
    joined = " | ".join(orders[0].errors)
    assert "must be an object" in joined
    assert "unknown field(s): surprise" in joined
    with pytest.raises(ValidationError) as raised:
        parse_orders(
            "idempotency_key,kind,customer_id,customer_name,site_id,start_date,"
            "end_date,valid_until,deposit_cents,notes,sku,quantity,weekly_rate_cents\n",
            "csv",
        )
    assert raised.value.code == "intake_no_orders"


def test_asset_refusals(db: Database, actor: str) -> None:
    from standfast.assets import (
        create_asset,
        dispose_asset,
        list_assets,
        run_depreciation_range,
    )

    with pytest.raises(ValidationError):
        create_asset(
            db,
            actor=actor,
            kind="equipment",
            name="Hoist",
            acquired_on=date(2026, 1, 1),
            cost_cents=1000,
            life_months=12,
            residual_cents=2000,
        )
    with pytest.raises(NotFoundError):
        create_asset(
            db,
            actor=actor,
            kind="vehicle",
            name="Truck",
            acquired_on=date(2026, 1, 1),
            cost_cents=1000,
            life_months=12,
            vehicle_id=99,
        )
    with pytest.raises(NotFoundError):
        create_asset(
            db,
            actor=actor,
            kind="component_batch",
            name="Boards",
            acquired_on=date(2026, 1, 1),
            cost_cents=1000,
            life_months=12,
            component_sku="NOPE-1",
        )
    with pytest.raises(ValidationError):
        list_assets(db, status="bogus")
    with pytest.raises(ValidationError):
        list_assets(db, kind="bogus")
    asset = create_asset(
        db,
        actor=actor,
        kind="equipment",
        name="Hoist",
        acquired_on=date(2026, 1, 1),
        cost_cents=12000,
        life_months=12,
    )
    with pytest.raises(ValidationError):
        dispose_asset(
            db,
            actor=actor,
            asset_id=int(asset["id"]),
            disposed_on=date(2025, 12, 31),
            proceeds_cents=0,
            reason="scrap",
        )
    with pytest.raises(ValidationError):
        run_depreciation_range(db, actor=actor, from_period="2026-03", to_period="2026-01")
    with pytest.raises(ValidationError):
        run_depreciation_range(db, actor=actor, from_period="2020-01", to_period="2026-01")


def test_kit_and_list_refusals(db: Database, actor: str) -> None:
    from standfast.disputes import list_disputes
    from standfast.kits import create_kit, list_kits, set_kit_item, set_kit_status, update_kit
    from standfast.scaffold_tags import list_tags
    from standfast.waivers import list_products, list_waivers

    _component(db, actor)
    kit = create_kit(db, actor=actor, code="KIT-1", name="Starter kit")
    with pytest.raises(ValidationError):
        list_kits(db, status="bogus")
    updated = update_kit(db, actor=actor, kit_id=int(kit["id"]), name="Renamed", description="desc")
    assert updated["name"] == "Renamed"
    with pytest.raises(ValidationError):
        update_kit(db, actor=actor, kit_id=int(kit["id"]))
    with pytest.raises(ValidationError):
        set_kit_status(db, actor=actor, kit_id=int(kit["id"]), status="bogus")
    set_component_status(db, actor=actor, sku="BOARD-225", status="retired")
    with pytest.raises(ConflictError):
        set_kit_item(db, actor=actor, kit_id=int(kit["id"]), sku="BOARD-225", quantity=1)
    with pytest.raises(NotFoundError):
        set_kit_item(db, actor=actor, kit_id=int(kit["id"]), sku="NOPE-1", quantity=1)
    with pytest.raises(ValidationError):
        list_products(db, status="bogus")
    assert list_products(db, status="active") == []
    with pytest.raises(ValidationError):
        list_waivers(db, status="bogus")
    with pytest.raises(ValidationError):
        list_disputes(db, status="bogus")
    with pytest.raises(ValidationError):
        list_tags(db, status="bogus")


def test_report_and_payroll_refusals(db: Database, actor: str) -> None:
    from standfast.designs import parse_spec_json, save_design
    from standfast.payroll_reports import deduction_totals, ytd_report
    from standfast.report_builder import list_definitions, set_definition_status

    with pytest.raises(ValidationError):
        ytd_report(db, year=1999)
    with pytest.raises(ValidationError):
        deduction_totals(db, date_from=date(2026, 2, 1), date_to=date(2026, 1, 1))
    assert deduction_totals(db, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31)) == []
    with pytest.raises(ValidationError):
        list_definitions(db, status="bogus")
    with pytest.raises(ValidationError):
        set_definition_status(db, actor=actor, definition_id=99, status="bogus")
    with pytest.raises(NotFoundError):
        set_definition_status(db, actor=actor, definition_id=99, status="archived")
    with pytest.raises(ValidationError) as raised:
        parse_spec_json("[1, 2]")
    assert raised.value.code == "spec_json_invalid"
    with pytest.raises(ValidationError):
        parse_spec_json("{not json")
    with pytest.raises(NotFoundError):
        save_design(
            db,
            actor=actor,
            name="Orphan",
            kind="birdcage",
            spec={"length_m": "6", "width_m": "4", "height_m": "6"},
            customer_id=99,
        )
    with pytest.raises(NotFoundError):
        save_design(
            db,
            actor=actor,
            name="Orphan",
            kind="birdcage",
            spec={"length_m": "6", "width_m": "4", "height_m": "6"},
            site_id=99,
        )


def test_notify_queue_variables_must_be_json_object(cli) -> None:  # type: ignore[no-untyped-def]
    code, _out, _err = cli("init")
    assert code == 0
    code, _out, err = cli(
        "notify",
        "queue",
        "--template",
        "invoice_issued",
        "--customer-id",
        "1",
        "--variables",
        "{not json",
    )
    assert code == 2
    assert "variables" in err
    code, _out, err = cli(
        "notify",
        "queue",
        "--template",
        "invoice_issued",
        "--customer-id",
        "1",
        "--variables",
        "[1, 2]",
    )
    assert code == 2
    assert "JSON object" in err

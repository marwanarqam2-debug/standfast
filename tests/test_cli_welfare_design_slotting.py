"""CLI: welfare, near-miss, design-check and slotting commands."""

from __future__ import annotations

import json


def test_welfare_and_near_miss_cli(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("crew", "add", "--name", "Alpha")[0] == 0
    code, out, _ = cli("crew", "member-add", "1", "--name", "Pat", "--hourly-rate", "25.00")
    assert code == 0, out
    code, out, _ = cli(
        "welfare", "check", "--member-id", "1", "--as-of", "2026-12-27", as_json=True
    )
    assert code == 0, out
    check = json.loads(out)
    assert check["fatigue_band"] == "ok"
    assert check["worked_minutes"] == 0
    code, out, _ = cli(
        "welfare",
        "action-add",
        "--check-id",
        "1",
        "--kind",
        "rest_day",
        "--description",
        "rest before next erection",
        "--owner",
        "Pat",
        "--due-on",
        "2027-01-05",
        as_json=True,
    )
    assert code == 0, out
    code, _, err = cli("welfare", "complete", "1", actor="bea")
    assert code == 1
    assert "still open" in err
    code, out, _ = cli(
        "welfare", "action-done", "1", "--evidence", "roster updated", actor="bea", as_json=True
    )
    assert code == 0, out
    code, out, _ = cli("welfare", "complete", "1", actor="bea", as_json=True)
    assert code == 0, out
    assert json.loads(out)["status"] == "completed"
    code, out, _ = cli(
        "near-miss",
        "log",
        "--occurred-on",
        "2026-12-20",
        "--category",
        "falling_object",
        "--severity",
        "high",
        "--description",
        "coupler dropped",
        "--member-id",
        "1",
        as_json=True,
    )
    assert code == 0, out
    code, _, err = cli("near-miss", "review", "1", "--review-notes", "fine")
    assert code == 2
    assert "cannot review" in err
    code, out, _ = cli(
        "near-miss", "review", "1", "--review-notes", "tethers issued", actor="bea", as_json=True
    )
    assert code == 0, out
    assert json.loads(out)["status"] == "reviewed"
    code, out, _ = cli("report", "welfare-summary", "--as-of", "2026-12-27", as_json=True)
    assert code == 0, out
    assert json.loads(out)["checks"]["completed"] == 1


def test_design_check_cli(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "design",
        "save",
        "--name",
        "Atrium",
        "--kind",
        "birdcage",
        "--spec-json",
        '{"length_m": "6", "width_m": "4", "height_m": "6"}',
        as_json=True,
    )
    assert code == 0, out
    code, _, err = cli("design-check", "open", "--design-id", "1", "--checker", "sam")
    assert code == 2
    assert "different person" in err
    code, out, _ = cli("design-check", "open", "--design-id", "1", "--checker", "bea", as_json=True)
    assert code == 0, out
    code, out, _ = cli(
        "design-check",
        "finding-add",
        "--check-id",
        "1",
        "--severity",
        "minor",
        "--category",
        "documentation",
        "--description",
        "revision not cited",
        actor="bea",
        as_json=True,
    )
    assert code == 0, out
    code, out, _ = cli(
        "design-check", "decide", "1", "--summary", "sound", actor="bea", as_json=True
    )
    assert code == 0, out
    assert json.loads(out)["verdict"] == "pass_with_comments"
    code, out, _ = cli("report", "design-check-summary", as_json=True)
    assert code == 0, out
    assert json.loads(out)["checks"]["signed_off"] == 1


def test_slotting_cli(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North")[0] == 0
    assert cli("yard", "add", "--name", "South")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1")[0] == 0
    assert cli("location", "add", "--yard-id", "2", "--code", "B1")[0] == 0
    code, out, _ = cli(
        "component",
        "add",
        "--sku",
        "TUBE-1",
        "--name",
        "Tube",
        "--category",
        "tube",
        "--stock",
        "200",
    )
    assert code == 0, out
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-1",
            "--location-id",
            "1",
            "--quantity",
            "60",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-1",
            "--location-id",
            "2",
            "--quantity",
            "80",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "pick",
            "--sku",
            "TUBE-1",
            "--location-id",
            "1",
            "--quantity",
            "50",
        )[0]
        == 0
    )
    code, out, _ = cli("slotting", "frequency", "--yard-id", "1", as_json=True)
    assert code == 0, out
    assert json.loads(out)[0]["pick_quantity"] == 50
    code, out, _ = cli("slotting", "plan", "--yard-id", "1", as_json=True)
    assert code == 0, out
    plan = json.loads(out)
    assert plan["lines"][0]["quantity"] == 40
    code, _, err = cli("slotting", "apply", "1")
    assert code == 2
    assert "cannot apply" in err
    code, out, _ = cli("slotting", "apply", "1", actor="bea", as_json=True)
    assert code == 0, out
    assert json.loads(out)["status"] == "applied"
    code, out, _ = cli("report", "slotting-summary", as_json=True)
    assert code == 0, out
    assert json.loads(out)["plans"]["applied"] == 1

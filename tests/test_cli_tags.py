"""CLI: scaffold tag commands through the real entry point."""

from __future__ import annotations

import json


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "100",
        )[0]
        == 0
    )
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-12-01",
            "--expected-end",
            "2027-02-01",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-1", "--quantity", "5")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0


def test_tag_cli_round_trip(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "scaffold-tag",
        "add",
        "--hire-id",
        "1",
        "--label",
        "North",
        "--issued-on",
        "2026-12-03",
        as_json=True,
    )
    assert code == 0
    tag = json.loads(out)
    assert tag["current_kind"] == "red"
    code, out, _ = cli("scaffold-tag", "report", "--as-of", "2026-12-03", as_json=True)
    assert code == 0
    assert json.loads(out)["active_by_kind"]["red"] == 1
    code, out, _ = cli("scaffold-tag", "list", "--kind", "red", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("document", "scaffold-tag", "1", "--date", "2026-12-03")
    assert code == 0 and "DO NOT USE" in out
    code, out, _ = cli(
        "scaffold-tag",
        "retire",
        "1",
        "--retired-on",
        "2026-12-20",
        "--reason",
        "struck",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "retired"

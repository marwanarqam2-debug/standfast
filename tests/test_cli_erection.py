"""Erection CLI end to end."""

from __future__ import annotations

import json


def test_erection_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "erection",
        "plan-add",
        "--name",
        "North elevation",
        "--planned-start",
        "2026-02-02",
        "--planned-end",
        "2026-02-13",
        as_json=True,
    )
    assert code == 0
    plan_id = json.loads(out)["id"]
    for title, weight, start, end in (
        ("Base", "4000", "2026-02-02", "2026-02-03"),
        ("Lifts", "6000", "2026-02-04", "2026-02-10"),
    ):
        code, out, _ = cli(
            "erection",
            "step-add",
            str(plan_id),
            "--title",
            title,
            "--planned-start",
            start,
            "--planned-end",
            end,
            "--weight-bp",
            weight,
            as_json=True,
        )
        assert code == 0
    assert cli("erection", "plan-activate", str(plan_id), "--as-of", "2026-02-02")[0] == 0
    code, out, _ = cli("erection", "plan-show", str(plan_id), as_json=True)
    steps = json.loads(out)["steps"]
    first, second = steps[0]["id"], steps[1]["id"]
    assert cli("erection", "step-start", str(first), "--as-of", "2026-02-02")[0] == 0
    assert cli("erection", "step-complete", str(first), "--as-of", "2026-02-03")[0] == 0
    assert cli("erection", "step-start", str(second), "--as-of", "2026-02-04")[0] == 0
    assert cli("erection", "step-complete", str(second), "--as-of", "2026-02-10")[0] == 0
    code, out, _ = cli(
        "erection",
        "plan-complete",
        str(plan_id),
        "--as-of",
        "2026-02-10",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["progress_bp"] == 10_000
    code, out, _ = cli("erection", "plan-list")
    assert code == 0 and "ERE-" in out

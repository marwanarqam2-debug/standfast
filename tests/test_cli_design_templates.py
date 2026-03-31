"""CLI: design library template commands."""

from __future__ import annotations

import json


def test_design_template_cli_round_trip(cli) -> None:
    code, _, _ = cli("init")
    assert code == 0
    code, out, err = cli(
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
    assert code == 0, err
    design_id = json.loads(out)["id"]
    code, _, err = cli("design", "template-add", str(design_id), "--name", "Std birdcage")
    assert code == 2 and "finalised" in err
    code, _, _ = cli("design", "finalise", str(design_id))
    assert code == 0
    code, out, err = cli(
        "design",
        "template-add",
        str(design_id),
        "--name",
        "Std birdcage",
        as_json=True,
    )
    assert code == 0, err
    template_id = json.loads(out)["id"]
    code, out, _ = cli("design", "template-list", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, err = cli(
        "design",
        "template-instantiate",
        str(template_id),
        "--name",
        "Taller",
        "--overrides-json",
        '{"height_m": "9"}',
        as_json=True,
    )
    assert code == 0, err
    result = json.loads(out)
    assert result["design"]["spec"]["height_m"] == "9"
    code, out, _ = cli("design", "template-show", str(template_id), as_json=True)
    assert json.loads(out)["use_count"] == 1
    code, out, _ = cli("design", "template-usage", as_json=True)
    assert json.loads(out)["total_uses"] == 1
    code, _, _ = cli("design", "template-archive", str(template_id))
    assert code == 0
    code, _, err = cli("design", "template-instantiate", str(template_id), "--name", "Late")
    assert code == 1 and "archived" in err

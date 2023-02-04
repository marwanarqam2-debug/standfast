"""Design CLI: every kind, saved designs, exit codes."""

from __future__ import annotations

import json

from standfast.cli import main


def run(capsys, tmp_path, *argv: str, actor: str | None = "sam") -> tuple[int, object]:
    args = ["--db", str(tmp_path / "yard.db"), "--json"]
    if actor:
        args += ["--actor", actor]
    code = main([*args, *argv])
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def test_design_variant_commands(capsys, tmp_path) -> None:
    cases = [
        (("design", "birdcage", "--length", "6", "--width", "4", "--height", "6"), "birdcage"),
        (("design", "stair-tower", "--height", "6"), "stair_tower"),
        (("design", "loading-bay", "--width", "4", "--depth", "2", "--height", "6"), "loading_bay"),
        (("design", "cantilever", "--projection", "2", "--width", "4"), "cantilever"),
        (
            ("design", "chimney-saddle", "--chimney-width", "1", "--chimney-depth", "1"),
            "chimney_saddle",
        ),
    ]
    for argv, kind in cases:
        code, payload = run(capsys, tmp_path, *argv, actor=None)
        assert code == 0, argv
        assert payload["kind"] == kind  # type: ignore[index]
        assert "not structural certification" in payload["disclaimer"]  # type: ignore[index]
    code, payload = run(capsys, tmp_path, "design", "kinds", actor=None)
    assert code == 0
    assert len(payload) == 6  # type: ignore[arg-type]


def test_design_save_revise_compare_trace_flow(capsys, tmp_path) -> None:
    assert run(capsys, tmp_path, "init")[0] == 0
    code, saved = run(
        capsys,
        tmp_path,
        "design",
        "save",
        "--name",
        "Atrium",
        "--kind",
        "birdcage",
        "--spec-json",
        '{"length_m": "6", "width_m": "4", "height_m": "6"}',
    )
    assert code == 0
    design_id = saved["id"]  # type: ignore[index]
    code, revised = run(
        capsys,
        tmp_path,
        "design",
        "revise",
        str(design_id),
        "--spec-json",
        '{"length_m": "8", "width_m": "4", "height_m": "6"}',
    )
    assert code == 0
    assert revised["revision"] == 2  # type: ignore[index]
    code, diff = run(capsys, tmp_path, "design", "compare", str(design_id), str(revised["id"]))  # type: ignore[index]
    assert code == 0
    assert diff["totals"]["total_components"]["difference"] > 0  # type: ignore[index]
    code, trace = run(capsys, tmp_path, "design", "trace", str(revised["id"]))  # type: ignore[index]
    assert code == 0
    assert trace["quotes"] == []  # type: ignore[index]
    code, listing = run(capsys, tmp_path, "design", "list", "--status", "superseded")
    assert [row["id"] for row in listing] == [design_id]  # type: ignore[union-attr]
    code, _ = run(capsys, tmp_path, "design", "finalise", str(revised["id"]))  # type: ignore[index]
    assert code == 0


def test_design_save_bad_spec_json_exit_2(capsys, tmp_path) -> None:
    assert run(capsys, tmp_path, "init")[0] == 0
    code, _ = run(
        capsys,
        tmp_path,
        "design",
        "save",
        "--name",
        "X",
        "--kind",
        "birdcage",
        "--spec-json",
        "not json",
    )
    assert code == 2

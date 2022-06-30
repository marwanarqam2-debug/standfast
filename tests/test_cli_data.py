"""CLI end-to-end: export (import and backup join in later slices)."""

from __future__ import annotations

import json
import stat

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "=Acme Builders")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "10",
        )[0]
        == 0
    )


def test_export_json_stdout_and_file(cli, tmp_path) -> None:
    seed(cli)
    code, out, _ = cli("export", "json", as_json=True)
    assert code == 0
    envelope = json.loads(out)
    assert envelope["counts"]["customers"] == 1
    assert envelope["entities"]["components"][0]["sku"] == "TUBE-48"
    target = tmp_path / "export.json"
    code, out, _ = cli("export", "json", "--output", str(target), as_json=True)
    assert code == 0
    summary = json.loads(out)
    assert summary["counts"]["customers"] == 1
    assert json.loads(target.read_text())["format"] == "standfast-export"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    code, _, err = cli("export", "json", "--output", str(target))
    assert code == 1
    assert "export_file_exists" in err
    code, _, _ = cli("export", "json", "--output", str(target), "--overwrite")
    assert code == 0


def test_export_csv_stdout_file_and_actor(cli, tmp_path) -> None:
    seed(cli)
    code, out, _ = cli("export", "csv", "customers", as_json=True)
    assert code == 0
    payload = json.loads(out)
    assert payload["row_count"] == 1
    assert "'=Acme Builders" in payload["content"]
    target = tmp_path / "customers.csv"
    code, out, _ = cli("export", "csv", "customers", "--output", str(target))
    assert code == 0
    assert "row_count=1" in out
    assert "'=Acme Builders" in target.read_text()
    code, _, err = cli("export", "csv", "customers", actor=None)
    assert code == 2
    assert "actor_required" in err


def test_import_cli_dry_run_partial_and_duplicate_modes(cli, tmp_path) -> None:
    seed(cli)
    source = tmp_path / "customers.csv"
    source.write_text("name,email\nBeta,beta@example.com\nGamma,not-an-email\n")
    code, out, _ = cli("import", "customers", str(source), "--dry-run", as_json=True)
    assert code == 1
    report = json.loads(out)
    assert report["dry_run"] is True
    assert (report["created"], report["failed"]) == (1, 1)
    assert report["errors"][0]["row"] == 3
    code, out, _ = cli("customer", "list", as_json=True)
    assert [row["name"] for row in json.loads(out)] == ["=Acme Builders"]
    code, out, _ = cli("import", "customers", str(source), as_json=True)
    assert code == 1  # partial: Beta applied, Gamma refused
    code, out, _ = cli("customer", "list", as_json=True)
    assert sorted(row["name"] for row in json.loads(out)) == ["=Acme Builders", "Beta"]
    code, out, _ = cli("import", "customers", str(source), "--on-duplicate", "skip", as_json=True)
    assert code == 1  # Gamma still fails; Beta is skipped, not an error
    assert json.loads(out)["skipped"] == 1
    clean = tmp_path / "suppliers.json"
    clean.write_text('[{"name": "TubeCo"}]')
    code, out, _ = cli("import", "suppliers", str(clean))
    assert code == 0
    assert "created=1" in out
    code, _, err = cli("import", "customers", str(tmp_path / "missing.csv"))
    assert code == 1
    assert "import_file_not_found" in err

"""Document commands through the CLI: render, save, numbering."""

from __future__ import annotations
import sys

import json
import os
import stat

import pytest
from tests.test_analytics_revenue import seed

from standfast.cli import main
from standfast.store import Database


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = tmp_path / "yard.db"
    database = Database(db_path)
    database.initialise()
    seed(database, "sam")

    def run(*argv: str, as_json: bool = False, actor: str | None = "sam"):
        args = ["--db", str(db_path)]
        if actor:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def test_document_render_text_html_json(cli) -> None:
    code, out, _ = cli("document", "invoice", "1", "--date", "2026-02-15")
    assert code == 0 and "Invoice" in out and "Balance due: 22.80" in out
    code, out, _ = cli("document", "invoice", "1", "--format", "html")
    assert code == 0 and out.startswith("<!DOCTYPE html>")
    code, out, _ = cli("document", "hire-contract", "1", as_json=True)
    payload = json.loads(out)
    assert payload["kind"] == "hire_contract"
    assert payload["company"]["name"] == "Standfast"
    code, out, _ = cli("document", "statement", "1", "--date", "2026-03-31")
    assert code == 0 and "Statement of Account" in out


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_document_save_numbers_and_refuses_overwrite(cli, tmp_path) -> None:
    target = tmp_path / "invoice.html"
    code, out, err = cli(
        "document",
        "invoice",
        "1",
        "--format",
        "html",
        "--output",
        str(target),
        as_json=True,
    )
    assert code == 0, err
    result = json.loads(out)
    assert result["number"] == "INV-000001"
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
    assert "INV-000001" in target.read_text()
    code, _, err = cli("document", "invoice", "1", "--output", str(target))
    assert code == 1 and "document_file_exists" in err
    code, out, _ = cli(
        "document", "invoice", "1", "--output", str(target), "--overwrite", as_json=True
    )
    assert code == 0 and json.loads(out)["number"] == "INV-000002"
    code, _, _ = cli("document", "invoice", "1", "--output", str(tmp_path / "x.txt"), actor=None)
    assert code == 2  # saving is a mutation: actor required


def test_document_unknown_record(cli) -> None:
    code, _, err = cli("document", "invoice", "999")
    assert code == 1 and "invoice_not_found" in err
    code, _, err = cli("document", "handover")
    assert code == 1 and "handover_target_required" in err

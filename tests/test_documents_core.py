"""Document rendering, escaping, numbering and saving."""

from __future__ import annotations

import os
import stat
import sys
from datetime import date

import pytest

from standfast.documents.core import (
    allocate_number,
    new_document,
    render_document,
    render_html,
    render_text,
    save_document,
)
from standfast.errors import ConflictError, ValidationError
from standfast.settings import set_setting
from standfast.store import Database


def sample(db: Database):
    return new_document(
        db,
        kind="invoice",
        title="Invoice",
        reference="INV-000001",
        party_name="Acme <script>alert(1)</script> & Sons",
        issued_on=date(2026, 1, 20),
        party_lines=["1 Yard Road"],
        meta=[("Due", "2026-02-19")],
        sections=[
            {
                "heading": "Lines",
                "table": {
                    "headers": ["Description", "Amount"],
                    "rows": [["Board <b>hire</b>", "24.00"]],
                },
            }
        ],
        totals=[("Total due", 4280)],
        notes=["Pay by bank transfer."],
    )


def test_render_text_deterministic(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="company.name", value="Acme Scaffold Ltd")
    set_setting(db, actor=actor, key="company.currency_code", value="GBP")
    document = sample(db)
    text = render_text(document)
    assert text == render_text(sample(db))
    assert text.startswith("Acme Scaffold Ltd\n")
    assert "Invoice INV-000001" in text
    assert "Total due: GBP 42.80" in text
    assert "Acme <script>" in text  # text is not markup


def test_render_html_escapes_everything(db: Database) -> None:
    page = render_html(sample(db))
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "Board &lt;b&gt;hire&lt;/b&gt;" in page
    assert page.startswith("<!DOCTYPE html>")


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_numbering_and_save(db: Database, actor: str, tmp_path) -> None:
    document = sample(db)
    target = tmp_path / "invoice.txt"
    result = save_document(db, actor=actor, document=document, output=target)
    assert result["number"] == "INV-000001"
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
    assert "Invoice INV-000001" in target.read_text()
    # Refused overwrite burns no number.
    with pytest.raises(ConflictError):
        save_document(db, actor=actor, document=sample(db), output=target)
    second = save_document(
        db, actor=actor, document=sample(db), output=tmp_path / "two.html", format="html"
    )
    assert second["number"] == "INV-000002"
    assert allocate_number(db, actor=actor, kind="quote", reference="Q-1") == "QUO-000001"
    with pytest.raises(ValidationError):
        render_document(document, format="pdf")
    with pytest.raises(ValidationError):
        save_document(
            db, actor=actor, document=sample(db), output=tmp_path / "x.json", format="json"
        )


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_failed_write_burns_no_number(db: Database, actor: str, tmp_path) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    with pytest.raises(OSError):
        save_document(db, actor=actor, document=sample(db), output=directory, overwrite=True)
    result = save_document(db, actor=actor, document=sample(db), output=tmp_path / "ok.txt")
    assert result["number"] == "INV-000001"

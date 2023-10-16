"""Hire-purchase statement document."""

from __future__ import annotations

from datetime import date

from tests.test_hp_lifecycle import active

from standfast.documents.commercial import hp_statement_document
from standfast.documents.core import render_document
from standfast.store import Database


def test_hp_statement_document(db: Database) -> None:
    agreement = active(db)
    document = hp_statement_document(db, int(agreement["id"]), issued_on=date(2026, 2, 1))
    assert document["kind"] == "hp_statement"
    assert document["reference"] == "HP-000001"
    text = render_document(document, format="text")
    assert "Hire-Purchase Statement" in text
    assert "TUBE-48" in text
    html = render_document(document, format="html")
    assert "Acme Builders" in html

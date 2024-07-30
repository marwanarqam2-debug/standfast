"""Test certificate document."""

from __future__ import annotations

import json
from datetime import date

from standfast.components import create_component
from standfast.documents.core import DOCUMENT_KINDS, render_text
from standfast.documents.test_certificate import (
    test_certificate_document as build_certificate,
)
from standfast.store import Database
from standfast.testing import record_test


def test_certificate_states_batch_and_scope(db: Database) -> None:
    create_component(
        db,
        actor="sam",
        sku="COUPLER-1",
        name="Double coupler",
        category="coupler",
        stock_total=100,
    )
    record = record_test(
        db,
        actor="sam",
        sku="COUPLER-1",
        quantity_tested=40,
        quantity_failed=3,
        tester="pat",
        tested_on=date(2026, 12, 25),
        kind="visual",
        method="look",
    )
    document = build_certificate(db, int(record["id"]), issued_on=date(2026, 12, 26))
    assert document["kind"] == "test_certificate"
    assert "test_certificate" in DOCUMENT_KINDS
    text = render_text(document)
    assert "TEST-000001" in text
    assert "3 failed unit(s) moved to quarantine" in text
    assert "Units not in the batch are not certified" in text


def test_certificate_cli(cli) -> None:
    assert cli("init")[0] == 0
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
            "10",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "testing",
        "record",
        "--sku",
        "TUBE-1",
        "--quantity-tested",
        "10",
        "--quantity-failed",
        "0",
        "--tester",
        "pat",
        "--kind",
        "load",
        "--method",
        "proof",
        as_json=True,
    )
    assert code == 0
    test_id = json.loads(out)["id"]
    code, out, _ = cli("document", "test-certificate", str(test_id))
    assert code == 0
    assert "Component test certificate" in out

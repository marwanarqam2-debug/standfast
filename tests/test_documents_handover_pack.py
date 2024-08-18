"""Handover pack manifest: hashed index, honest missing section."""

from __future__ import annotations

import hashlib
import sys
from datetime import date

import pytest

from standfast.documents.builders import hire_contract_document
from standfast.documents.core import render_text, save_document
from standfast.documents.handover_pack import handover_pack_document, handover_pack_index
from standfast.store import Database

NOW = "2026-12-25T00:00:00+00:00"
ISSUED = date(2026, 12, 25)


def _seed_hire(db: Database, *, complete: bool) -> int:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at)"
            " VALUES ('HIRE-000001', 1, 'on_hire', '2026-12-01', '2027-02-01',"
            " 'sam', ?)",
            (NOW,),
        )
        if complete:
            conn.execute(
                "INSERT INTO inspections (hire_id, inspector, inspected_on, result,"
                " next_due_date, created_at)"
                " VALUES (1, 'Jo', '2026-12-20', 'pass', '2026-12-27', ?)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO risk_assessments (reference, title, hire_id, assessor,"
                " assessed_on, status, approved_by, approved_on, residual_risk_score, created_by,"
                " created_at) VALUES ('RAMS-000001', 'Facade erection', 1, 'Jo',"
                " '2026-11-30', 'approved', 'Sam', '2026-12-01', 6, 'sam', ?)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date,"
                " window_start, window_end, status, created_by, created_at)"
                " VALUES ('DEL-000001', 'delivery', 1, '2026-12-01', '08:00', '10:00', 'planned',"
                " 'sam', ?)",
                (NOW,),
            )
    return 1


def test_pack_complete_with_hashes(db: Database) -> None:
    hire_id = _seed_hire(db, complete=True)
    index = handover_pack_index(db, hire_id, issued_on=ISSUED)
    assert index["complete"] is True
    assert index["missing"] == []
    assert [entry["kind"] for entry in index["entries"]] == [
        "hire_contract",
        "handover_certificate",
        "risk_assessment",
        "delivery_note",
    ]
    contract_text = render_text(hire_contract_document(db, hire_id, issued_on=ISSUED))
    assert index["entries"][0]["sha256"] == hashlib.sha256(contract_text.encode()).hexdigest()
    assert all(len(entry["sha256"]) == 64 for entry in index["entries"])


def test_pack_missing_is_stated(db: Database) -> None:
    hire_id = _seed_hire(db, complete=False)
    index = handover_pack_index(db, hire_id, issued_on=ISSUED)
    assert index["complete"] is False
    assert len(index["missing"]) == 3
    document = handover_pack_document(db, hire_id, issued_on=ISSUED)
    text = render_text(document)
    assert "Missing from this pack" in text
    assert "no inspection recorded" in text
    assert "Complete: no" in text


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_pack_manifest_saves_numbered(db: Database, actor: str, tmp_path) -> None:
    hire_id = _seed_hire(db, complete=True)
    document = handover_pack_document(db, hire_id, issued_on=ISSUED)
    result = save_document(db, actor=actor, document=document, output=tmp_path / "pack.txt")
    assert result["number"] == "HPACK-000001"
    assert "Handover Pack Manifest HPACK-000001" in (tmp_path / "pack.txt").read_text()


def test_handover_pack_cli(cli) -> None:
    assert cli("init")[0] == 0
    code, _out, _ = cli("document", "handover-pack", "999")
    assert code == 1

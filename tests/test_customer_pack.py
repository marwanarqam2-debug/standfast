"""Customer data pack: sections assembled from live records."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_site_ops import DAY, seed

from standfast.certifications import grant_certification
from standfast.documents.customer_pack import customer_pack_document
from standfast.errors import NotFoundError
from standfast.site_ops import record_induction
from standfast.site_snags import raise_snag
from standfast.store import Database


def _sections(pack: dict) -> dict[str, list]:
    return {section["heading"]: section["table"]["rows"] for section in pack["sections"]}


def test_pack_sections(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    raise_snag(db, actor=actor, hire_id=ids["hire_id"], title="Gap in guardrail", raised_on=DAY)
    record_induction(
        db,
        actor=actor,
        site_id=ids["site_id"],
        member_id=ids["members"][0],
        inducted_on=date(2026, 1, 5),
        expires_on=date(2026, 12, 31),
        inducted_by="Site manager",
    )
    grant_certification(
        db,
        actor=actor,
        member_id=ids["members"][0],
        code="SCAFFOLDER",
        issued_on=date(2025, 6, 1),
    )
    pack = customer_pack_document(db, ids["customer_id"], as_of=DAY)
    sections = _sections(pack)
    assert len(sections["Active hires"]) == 1
    assert sections["Open snags"][0][2] == "Gap in guardrail"
    assert sections["Crew inductions current on your sites"][0][1] == "Jo"
    cert_rows = sections["Crew certifications current"]
    assert cert_rows and cert_rows[0][0] == "Jo"
    assert pack["totals"]


def test_pack_unknown_customer(db: Database, actor: str) -> None:
    seed(db, actor)
    with pytest.raises(NotFoundError):
        customer_pack_document(db, 999, as_of=DAY)

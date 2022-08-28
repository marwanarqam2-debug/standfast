"""Document/settings edge cases: profiles, sites, credits, errors."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_analytics_revenue import seed

from standfast.catalogue import create_site
from standfast.documents.builders import (
    hire_contract_document,
    invoice_document,
    quote_document,
    statement_document,
)
from standfast.documents.core import (
    allocate_number,
    new_document,
    render_document,
    render_html,
    render_text,
)
from standfast.documents.operations import handover_certificate_document
from standfast.errors import NotFoundError, ValidationError
from standfast.hires import create_hire
from standfast.inspections import record_inspection
from standfast.payments import issue_credit_note
from standfast.quotes import add_quote_line, create_quote
from standfast.settings import parse_setting_input, set_setting
from standfast.store import Database


def test_company_profile_lines_and_footer(db: Database, actor: str) -> None:
    for key, value in [
        ("company.address", "1 Yard Road"),
        ("company.tax_id", "GB 123"),
        ("company.email", "ops@example.com"),
        ("company.phone", "01234"),
        ("documents.footer", "Registered in England."),
    ]:
        set_setting(db, actor=actor, key=key, value=value)
    document = new_document(
        db,
        kind="quote",
        title="Quote",
        reference="Q-1",
        party_name="Acme",
        issued_on=date(2026, 1, 1),
    )
    document["number"] = "QUO-000001"
    text = render_text(document)
    assert "Tax ID: GB 123" in text and "Reference: Q-1" in text
    assert text.rstrip().endswith("Registered in England.")
    page = render_html(document)
    assert "<footer>Registered in England.</footer>" in page
    assert "Reference: Q-1" in page
    assert render_document(document, format="json") is document
    with pytest.raises(ValidationError):
        new_document(db, kind="memo", title="Memo", reference="M-1", party_name="Acme")
    with pytest.raises(ValidationError):
        allocate_number(db, actor=actor, kind="memo", reference="M-1")


def test_settings_type_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="company.name", value=42)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="company.email", value=42)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="company.currency_code", value="GB1")
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="defaults.transport_base_cents", value=-5)
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="defaults.payment_terms_days", value="14")  # type: ignore[arg-type]
    assert parse_setting_input("company.name", "Acme") == "Acme"


def test_documents_with_site_notes_and_credit(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    site = create_site(
        db, actor=actor, customer_id=ids["acme"], name="Depot", address="2 Site Road"
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=ids["acme"],
        site_id=int(site["id"]),
        start_date=date(2026, 4, 6),
        expected_end_date=date(2026, 4, 20),
        notes="Gate code on file.",
    )
    text = render_text(hire_contract_document(db, int(hire["id"])))
    assert "Site: Depot, 2 Site Road" in text
    assert "Gate code on file." in text
    quote = create_quote(
        db,
        actor=actor,
        customer_id=ids["acme"],
        site_id=int(site["id"]),
        valid_until=date(2026, 5, 1),
        hire_start_date=date(2026, 5, 4),
        hire_end_date=date(2026, 5, 18),
        notes="Includes delivery.",
    )
    add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="TUBE-48", quantity=5)
    quote_text = render_text(quote_document(db, int(quote["id"])))
    assert "Site: Depot" in quote_text and "Includes delivery." in quote_text
    issue_credit_note(
        db,
        actor=actor,
        invoice_id=1,
        amount_cents=280,
        reason="Goodwill",
        issued_on=date(2026, 2, 20),
    )
    invoice_text = render_text(invoice_document(db, 1, issued_on=date(2026, 2, 21)))
    assert "Credit notes" in invoice_text and "Goodwill" in invoice_text
    assert "Balance due: 20.00" in invoice_text
    with pytest.raises(NotFoundError):
        statement_document(db, 999)


def test_handover_no_defects_and_errors(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    record_inspection(
        db,
        actor=actor,
        hire_id=ids["hire"],
        inspected_on=date(2026, 1, 12),
        result="pass",
        notes="All sound.",
    )
    text = render_text(handover_certificate_document(db, hire_id=ids["hire"]))
    assert "No defects recorded." in text
    assert "All sound." in text
    with pytest.raises(NotFoundError):
        handover_certificate_document(db, inspection_id=999)
    with pytest.raises(NotFoundError):
        handover_certificate_document(db, hire_id=999)

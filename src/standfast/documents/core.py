"""Document structure, deterministic text/HTML rendering, numbering.

A document is a plain dict: kind, number, title, issued_on, company
profile, party, meta pairs, sections (paragraphs and/or tables),
totals in integer cents, notes and footer. Builders in
:mod:`standfast.documents.builders` assemble them from records; this
module renders them. Text is for printing/emailing as-is; HTML is a
single self-contained file with inline print CSS and every value
escaped -- customer names are data, never markup.

Numbering: previewing a document burns no number (it shows the
entity reference). Saving one allocates the next number for its
kind inside the audit transaction, so numbers are never reused and
a failed save leaves no gap.
"""

from __future__ import annotations

import hashlib
import html
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from standfast.errors import ConflictError, ValidationError
from standfast.files import write_private_file
from standfast.money import format_money
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_required
from standfast.validate import require_actor

# Kind -> saved-document number prefix. One registry: a kind
# without a prefix (or a prefix without a kind) cannot exist.
_NUMBER_PREFIX = {
    "hire_contract": "HIRE",
    "invoice": "INV",
    "quote": "QUO",
    "delivery_note": "DEL",
    "handover_certificate": "HOC",
    "statement": "STMT",
    "transfer_note": "TRN",
    "framework_contract": "FWC",
    "subcontractor_work_order": "WOR",
    "cross_hire_note": "XHN",
    "customer_pack": "PACK",
    "tender_bid": "BID",
    "budget_variance": "BVAR",
    "hp_statement": "HPS",
    "training_attendance": "TRN-ATT",
    "handover_pack": "HPACK",
    "payslip": "PAYSLIP",
    "test_certificate": "TCERT",
    "simulation_summary": "SIM",
    "portal_pack": "PPACK",
    "scaffold_tag": "TAGDOC",
    "dispute": "DSPDOC",
    "disposal_lot": "LOTDOC",
    "load_check": "LOADDOC",
    "programme": "PRGDOC",
    "waiver": "WVRDOC",
    "investigation": "INVGDOC",
    "approval": "APRDOC",
    "data_quality": "DQDOC",
    "roster": "ROSDOC",
    "lifecycle": "LIFEDOC",
    "contract_profitability": "CPDOC",
    "competency_statement": "COMPDOC",
    "yard_audit": "YADOC",
    "portal_grant": "PGRDOC",
    "extension_request": "EXTDOC",
    "pricing_experiment": "PRXDOC",
    "dismantle_plan": "DISDOC",
    "renewal_case": "RENDOC",
    "handover_record": "HOVDOC",
    "design_check_signoff": "DCHKDOC",
}

DOCUMENT_KINDS = tuple(_NUMBER_PREFIX)

FORMATS = ("text", "html", "json")


def new_document(
    db: Database,
    *,
    kind: str,
    title: str,
    reference: str,
    party_name: str,
    issued_on: date | None = None,
    party_lines: list[str] | None = None,
    meta: list[tuple[str, str]] | None = None,
    sections: list[Row] | None = None,
    totals: list[tuple[str, int]] | None = None,
    notes: list[str] | None = None,
) -> Row:
    """Assemble a document dict with the current company profile."""
    if kind not in DOCUMENT_KINDS:
        raise ValidationError(f"unknown document kind {kind!r}", code="document_kind_invalid")
    return {
        "kind": kind,
        "number": reference,
        "reference": reference,
        "title": title,
        "issued_on": (issued_on or date.today()).isoformat(),
        "company": company_profile(db),
        "party": {"name": party_name, "lines": party_lines or []},
        "meta": [{"label": label, "value": value} for label, value in meta or []],
        "sections": sections or [],
        "totals": [{"label": label, "amount_cents": amount} for label, amount in totals or []],
        "notes": notes or [],
    }


def table_section(heading: str, headers: list[str], rows: list[list[str]]) -> Row:
    """A document section with a table; the one shape builders use."""
    return {"heading": heading, "table": {"headers": headers, "rows": rows}}


def meta_pairs(*pairs: tuple[str, object | None]) -> list[tuple[str, str]]:
    """Document meta from stated pairs, absent values omitted.

    Builders used to assemble a meta list then append each optional
    pair behind its own ``if``; the rule -- a pair with no value is
    not printed -- is stated once here. Values are stringified at
    this edge, like every other document field.
    """
    return [(label, str(value)) for label, value in pairs if value is not None]


def notes_with(*notes: str | None) -> list[str]:
    """Document notes with absent/blank entries omitted, order kept."""
    return [note for note in notes if note]


def lines_section(heading: str, lines: list[str]) -> Row:
    """A document section of plain lines."""
    return {"heading": heading, "lines": lines}


def _money(document: Row, cents: int) -> str:
    code = str(document["company"].get("currency_code") or "")
    return f"{code} {format_money(cents)}" if code else format_money(cents)


def _company_lines(document: Row) -> list[str]:
    company = document["company"]
    lines = [str(company["name"])]
    for key in ("address", "tax_id", "email", "phone"):
        if company.get(key):
            label = {"tax_id": "Tax ID: "}.get(key, "")
            lines.append(f"{label}{company[key]}")
    return lines


def render_text(document: Row) -> str:
    """The document as plain text, deterministic line by line."""
    out: list[str] = []
    out.extend(_company_lines(document))
    out.append("")
    out.append(f"{document['title']} {document['number']}")
    out.append(f"Issued: {document['issued_on']}")
    if document["number"] != document["reference"]:
        out.append(f"Reference: {document['reference']}")
    out.append("")
    out.append(str(document["party"]["name"]))
    out.extend(str(line) for line in document["party"]["lines"] if line)
    if document["meta"]:
        out.append("")
        out.extend(f"{item['label']}: {item['value']}" for item in document["meta"])
    for section in document["sections"]:
        out.append("")
        out.append(str(section["heading"]))
        out.extend(str(line) for line in section.get("lines", []))
        table = section.get("table")
        if table:
            headers = [str(header) for header in table["headers"]]
            rows = [[str(cell) for cell in row] for row in table["rows"]]
            widths = [
                max(len(headers[index]), *(len(row[index]) for row in rows))
                if rows
                else len(headers[index])
                for index in range(len(headers))
            ]
            out.append("  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True)))
            out.append("  ".join("-" * w for w in widths))
            for row in rows:
                out.append("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)))
    if document["totals"]:
        out.append("")
        for total in document["totals"]:
            out.append(f"{total['label']}: {_money(document, int(total['amount_cents']))}")
    for note in document["notes"]:
        out.append("")
        out.append(str(note))
    footer = str(document["company"].get("footer") or "")
    if footer:
        out.append("")
        out.append(footer)
    return "\n".join(out) + "\n"


def render_html(document: Row) -> str:
    """The document as one self-contained HTML file, all values escaped."""
    esc = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{esc(str(document['title']))} {esc(str(document['number']))}</title>",
        "<style>body{font-family:sans-serif;margin:2rem;color:#111}"
        "table{border-collapse:collapse;margin:1rem 0}"
        "th,td{border:1px solid #999;padding:.3rem .6rem;text-align:left}"
        ".totals{font-weight:bold}@media print{body{margin:1rem}}</style>",
        "</head><body>",
        "<header>",
        *[f"<div>{esc(line)}</div>" for line in _company_lines(document)],
        "</header>",
        f"<h1>{esc(str(document['title']))} {esc(str(document['number']))}</h1>",
        f"<p>Issued: {esc(str(document['issued_on']))}</p>",
    ]
    if document["number"] != document["reference"]:
        parts.append(f"<p>Reference: {esc(str(document['reference']))}</p>")
    parts.append(f"<p><strong>{esc(str(document['party']['name']))}</strong>")
    for line in document["party"]["lines"]:
        if line:
            parts.append(f"<br>{esc(str(line))}")
    parts.append("</p>")
    if document["meta"]:
        parts.append("<table>")
        for item in document["meta"]:
            parts.append(
                f"<tr><th>{esc(str(item['label']))}</th><td>{esc(str(item['value']))}</td></tr>"
            )
        parts.append("</table>")
    for section in document["sections"]:
        parts.append(f"<h2>{esc(str(section['heading']))}</h2>")
        for line in section.get("lines", []):
            parts.append(f"<p>{esc(str(line))}</p>")
        table = section.get("table")
        if table:
            parts.append("<table><thead><tr>")
            parts.extend(f"<th>{esc(str(header))}</th>" for header in table["headers"])
            parts.append("</tr></thead><tbody>")
            for row in table["rows"]:
                parts.append(
                    "<tr>" + "".join(f"<td>{esc(str(cell))}</td>" for cell in row) + "</tr>"
                )
            parts.append("</tbody></table>")
    if document["totals"]:
        parts.append('<table class="totals">')
        for total in document["totals"]:
            parts.append(
                f"<tr><th>{esc(str(total['label']))}</th>"
                f"<td>{esc(_money(document, int(total['amount_cents'])))}</td></tr>"
            )
        parts.append("</table>")
    for note in document["notes"]:
        parts.append(f"<p>{esc(str(note))}</p>")
    footer = str(document["company"].get("footer") or "")
    if footer:
        parts.append(f"<footer>{esc(footer)}</footer>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def render_document(document: Row, *, format: str = "text") -> Any:
    """Render in ``text``/``html`` (str) or ``json`` (the dict itself)."""
    if format == "text":
        return render_text(document)
    if format == "html":
        return render_html(document)
    if format == "json":
        return document
    raise ValidationError(
        f"format must be one of {', '.join(FORMATS)}: {format!r}",
        code="document_format_invalid",
    )


def _allocate_number_conn(
    conn: sqlite3.Connection, *, db: Database, actor: str, kind: str, reference: str
) -> str:
    conn.execute(
        "INSERT INTO document_sequences (kind, next_number) VALUES (?, 1)"
        " ON CONFLICT(kind) DO NOTHING",
        (kind,),
    )
    row = fetch_required(conn, "SELECT next_number FROM document_sequences WHERE kind = ?", (kind,))
    number = int(row["next_number"])
    conn.execute(
        "UPDATE document_sequences SET next_number = ? WHERE kind = ?",
        (number + 1, kind),
    )
    allocated = f"{_NUMBER_PREFIX[kind]}-{number:06d}"
    db.audit(
        conn,
        actor,
        "document.number",
        "document",
        None,
        {"kind": kind, "number": allocated, "reference": reference},
    )
    return allocated


def allocate_number(db: Database, *, actor: str, kind: str, reference: str) -> str:
    """Allocate the next document number for ``kind``, audited."""
    actor = require_actor(actor)
    if kind not in DOCUMENT_KINDS:
        raise ValidationError(f"unknown document kind {kind!r}", code="document_kind_invalid")
    with db.transaction() as conn:
        return _allocate_number_conn(conn, db=db, actor=actor, kind=kind, reference=reference)


def save_document(
    db: Database,
    *,
    actor: str,
    document: Row,
    output: str | Path,
    format: str = "text",
    overwrite: bool = False,
) -> Row:
    """Allocate a number, render, and save atomically ``0600``.

    Refuses an existing target (unless ``overwrite``) *before*
    allocating, so a refused save burns no number. The save is
    audited with the number, reference, path and content hash.
    """
    actor = require_actor(actor)
    if format not in ("text", "html"):
        raise ValidationError(
            "saved documents are text or html; json is for stdout",
            code="document_format_invalid",
        )
    target = Path(output)
    if target.exists() and not overwrite:
        raise ConflictError(
            f"{target} already exists; pass overwrite to replace it",
            code="document_file_exists",
        )
    document = dict(document)
    if str(document["kind"]) not in DOCUMENT_KINDS:
        raise ValidationError(
            f"unknown document kind {document['kind']!r}", code="document_kind_invalid"
        )
    # Allocate, write and audit in one transaction: if the write
    # fails, the allocation rolls back with it, so a failed save
    # burns no number and leaves no gap.
    with db.transaction() as conn:
        document["number"] = _allocate_number_conn(
            conn,
            db=db,
            actor=actor,
            kind=str(document["kind"]),
            reference=str(document["reference"]),
        )
        content = str(render_document(document, format=format))
        written = write_private_file(
            target,
            content,
            overwrite=overwrite,
            exists_code="document_file_exists",
            prefix=".standfast-document-",
        )
        db.audit(
            conn,
            actor,
            "document.save",
            "document",
            None,
            {
                "kind": document["kind"],
                "number": document["number"],
                "reference": document["reference"],
                "path": str(target),
                "format": format,
                "sha256": hashlib.sha256(content.encode()).hexdigest(),
            },
        )
    return {
        "kind": document["kind"],
        "number": document["number"],
        "reference": document["reference"],
        "format": format,
        **written,
    }

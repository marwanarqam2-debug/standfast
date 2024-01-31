"""CLI document commands: render or save generated documents.

Without ``--output`` the document prints (text, HTML, or the
structured JSON with the global ``--json`` flag) and burns no
document number. With ``--output`` it is saved atomically ``0600``
under an allocated number, audited, and the save metadata prints
instead -- see docs/documents.md.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import NOT_HANDLED, optional_date
from standfast.documents.builders import (
    framework_contract_document,
    hire_contract_document,
    invoice_document,
    quote_document,
    statement_document,
)
from standfast.documents.commercial import (
    budget_variance_document,
    hp_statement_document,
    tender_bid_document,
)
from standfast.documents.core import render_document, save_document
from standfast.documents.customer_pack import customer_pack_document
from standfast.documents.operations import (
    cross_hire_note_document,
    delivery_note_document,
    handover_certificate_document,
    subcontractor_work_order_document,
    training_attendance_document,
    transfer_note_document,
)
from standfast.store import Database

_KINDS = (
    ("hire-contract", "hire_id", "hire contract summary"),
    ("invoice", "invoice_id", "invoice document"),
    ("quote", "quote_id", "quote document"),
    ("delivery-note", "delivery_id", "delivery/collection/transfer note"),
    ("statement", "customer_id", "statement of account"),
    ("transfer-note", "order_id", "yard-to-yard transfer note"),
    ("framework-contract", "contract_id", "framework contract summary"),
    ("work-order", "work_order_id", "subcontractor work order"),
    ("cross-hire-note", "order_id", "cross-hire note to the owning firm"),
    ("customer-pack", "customer_id", "customer data pack"),
    ("tender-bid", "tender_id", "tender bid summary"),
    ("budget-variance", "budget_id", "budget variance report"),
    ("hp-statement", "agreement_id", "hire-purchase statement"),
    ("training-attendance", "session_id", "training attendance sheet"),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    document = sub.add_parser("document", help="generated documents").add_subparsers(
        dest="subcommand", required=True
    )
    for name, id_name, help_text in _KINDS:
        parser = document.add_parser(name, help=help_text)
        parser.add_argument(id_name, type=int)
        _document_arguments(parser)
    handover = document.add_parser("handover", help="handover certificate from an inspection")
    handover.add_argument("--inspection-id", type=int)
    handover.add_argument("--hire-id", type=int, help="use the hire's latest inspection")
    _document_arguments(handover)


def _document_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        choices=["text", "html"],
        default="text",
        help="rendering format (default: text; --json prints the structure)",
    )
    parser.add_argument("--output", help="save to this file (0600, numbered, audited)")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")
    parser.add_argument("--date", help="issue date, ISO YYYY-MM-DD (default: today)")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    if args.command != "document":
        return NOT_HANDLED
    issued_on = optional_date(args.date, "issue date")
    builders = {
        "hire-contract": lambda: hire_contract_document(db, args.hire_id, issued_on=issued_on),
        "invoice": lambda: invoice_document(db, args.invoice_id, issued_on=issued_on),
        "quote": lambda: quote_document(db, args.quote_id, issued_on=issued_on),
        "delivery-note": lambda: delivery_note_document(db, args.delivery_id, issued_on=issued_on),
        "statement": lambda: statement_document(db, args.customer_id, as_of=issued_on),
        "transfer-note": lambda: transfer_note_document(db, args.order_id, issued_on=issued_on),
        "framework-contract": lambda: framework_contract_document(
            db, args.contract_id, issued_on=issued_on
        ),
        "work-order": lambda: subcontractor_work_order_document(
            db, args.work_order_id, issued_on=issued_on
        ),
        "cross-hire-note": lambda: cross_hire_note_document(db, args.order_id, issued_on=issued_on),
        "customer-pack": lambda: customer_pack_document(db, args.customer_id, as_of=issued_on),
        "tender-bid": lambda: tender_bid_document(db, args.tender_id, issued_on=issued_on),
        "budget-variance": lambda: budget_variance_document(
            db, args.budget_id, issued_on=issued_on
        ),
        "hp-statement": lambda: hp_statement_document(db, args.agreement_id, issued_on=issued_on),
        "training-attendance": lambda: training_attendance_document(
            db, args.session_id, issued_on=issued_on
        ),
        "handover": lambda: handover_certificate_document(
            db,
            inspection_id=args.inspection_id,
            hire_id=args.hire_id,
            issued_on=issued_on,
        ),
    }
    if args.subcommand not in builders:
        return NOT_HANDLED
    document = builders[args.subcommand]()
    if args.output:
        return save_document(
            db,
            actor=actor(args),
            document=document,
            output=args.output,
            format=args.format,
            overwrite=args.overwrite,
        )
    if args.json:
        return document
    return render_document(document, format=args.format)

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
from standfast.documents.disposal import disposal_lot_document
from standfast.documents.dispute import dispute_document
from standfast.documents.handover_pack import handover_pack_document
from standfast.documents.investigation import investigation_document
from standfast.documents.load_check import load_check_document
from standfast.documents.operations import (
    cross_hire_note_document,
    delivery_note_document,
    handover_certificate_document,
    subcontractor_work_order_document,
    training_attendance_document,
    transfer_note_document,
)
from standfast.documents.payslip import payslip_document
from standfast.documents.programme import programme_document
from standfast.documents.scaffold_tag import scaffold_tag_document
from standfast.documents.simulation import simulation_summary_document
from standfast.documents.test_certificate import test_certificate_document
from standfast.documents.waiver import waiver_document
from standfast.store import Database

#: subcommand -> (id argument, builder, date keyword, help text)
_BUILDERS = (
    ("hire-contract", "hire_id", hire_contract_document, "issued_on", "hire contract summary"),
    ("invoice", "invoice_id", invoice_document, "issued_on", "invoice document"),
    ("quote", "quote_id", quote_document, "issued_on", "quote document"),
    (
        "delivery-note",
        "delivery_id",
        delivery_note_document,
        "issued_on",
        "delivery/collection/transfer note",
    ),
    ("statement", "customer_id", statement_document, "as_of", "statement of account"),
    (
        "transfer-note",
        "order_id",
        transfer_note_document,
        "issued_on",
        "yard-to-yard transfer note",
    ),
    (
        "framework-contract",
        "contract_id",
        framework_contract_document,
        "issued_on",
        "framework contract summary",
    ),
    (
        "work-order",
        "work_order_id",
        subcontractor_work_order_document,
        "issued_on",
        "subcontractor work order",
    ),
    (
        "cross-hire-note",
        "order_id",
        cross_hire_note_document,
        "issued_on",
        "cross-hire note to the owning firm",
    ),
    ("customer-pack", "customer_id", customer_pack_document, "as_of", "customer data pack"),
    ("tender-bid", "tender_id", tender_bid_document, "issued_on", "tender bid summary"),
    (
        "budget-variance",
        "budget_id",
        budget_variance_document,
        "issued_on",
        "budget variance report",
    ),
    ("hp-statement", "agreement_id", hp_statement_document, "issued_on", "hire-purchase statement"),
    (
        "training-attendance",
        "session_id",
        training_attendance_document,
        "issued_on",
        "training attendance sheet",
    ),
    ("payslip", "pay_run_line_id", payslip_document, "issued_on", "member payslip"),
    (
        "test-certificate",
        "test_id",
        test_certificate_document,
        "issued_on",
        "component batch test certificate",
    ),
    (
        "simulation-summary",
        "run_id",
        simulation_summary_document,
        "issued_on",
        "what-if simulation run summary (projection)",
    ),
    (
        "scaffold-tag",
        "tag_id",
        scaffold_tag_document,
        "issued_on",
        "scaffold tag card with assessment history",
    ),
    (
        "dispute",
        "dispute_id",
        dispute_document,
        "issued_on",
        "dispute record with evidence trail",
    ),
    (
        "disposal-lot",
        "lot_id",
        disposal_lot_document,
        "issued_on",
        "disposal lot catalogue and sale record",
    ),
    (
        "load-check",
        "load_check_id",
        load_check_document,
        "issued_on",
        "load check report with assumptions and disclaimer",
    ),
    (
        "programme",
        "programme_id",
        programme_document,
        "issued_on",
        "programme summary with phases and critical path",
    ),
    (
        "waiver",
        "waiver_id",
        waiver_document,
        "issued_on",
        "damage waiver certificate with claims",
    ),
    (
        "investigation",
        "investigation_id",
        investigation_document,
        "issued_on",
        "investigation report with evidence and recommendations",
    ),
    (
        "handover-pack",
        "hire_id",
        handover_pack_document,
        "issued_on",
        "handover pack manifest with hashes",
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    document = sub.add_parser("document", help="generated documents").add_subparsers(
        dest="subcommand", required=True
    )
    for name, id_name, _builder, _date_kwarg, help_text in _BUILDERS:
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
        name: (builder, id_name, date_kwarg)
        for name, id_name, builder, date_kwarg, _help in _BUILDERS
    }
    if args.subcommand not in builders and args.subcommand != "handover":
        return NOT_HANDLED
    if args.subcommand == "handover":
        document = handover_certificate_document(
            db,
            inspection_id=args.inspection_id,
            hire_id=args.hire_id,
            issued_on=issued_on,
        )
    else:
        builder, id_name, date_kwarg = builders[args.subcommand]
        document = builder(db, getattr(args, id_name), **{date_kwarg: issued_on})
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

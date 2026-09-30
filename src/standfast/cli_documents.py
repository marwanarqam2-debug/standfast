"""CLI document commands: render or save generated documents.

Without ``--output`` the document prints (text, HTML, or the
structured JSON with the global ``--json`` flag) and burns no
document number. With ``--output`` it is saved atomically ``0600``
under an allocated number, audited, and the save metadata prints
instead -- see docs/documents.md.
"""

from __future__ import annotations

from typing import Any

from standfast.cli_args import CommandSpec, Handler, cli_module, id_arg, int_arg, optional_date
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
from standfast.documents.design_check import design_check_document
from standfast.documents.disposal import disposal_lot_document
from standfast.documents.dispute import dispute_document
from standfast.documents.experiment import dismantle_plan_document, experiment_document
from standfast.documents.extension import extension_request_document
from standfast.documents.governance import (
    approval_document,
    competency_statement_document,
    contract_profitability_document,
    data_quality_document,
    lifecycle_document,
    portal_grant_document,
    roster_document,
    yard_audit_document,
)
from standfast.documents.handover_pack import handover_pack_document
from standfast.documents.handover_record import handover_record_document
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
from standfast.documents.renewal import renewal_case_document
from standfast.documents.scaffold_tag import scaffold_tag_document
from standfast.documents.simulation import simulation_summary_document
from standfast.documents.test_certificate import test_certificate_document
from standfast.documents.waiver import waiver_document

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
        "approval",
        "chain_id",
        approval_document,
        "issued_on",
        "approval chain with ordered step decisions",
    ),
    (
        "data-quality",
        "run_id",
        data_quality_document,
        "issued_on",
        "data-quality run with stored violations",
    ),
    (
        "roster",
        "period_id",
        roster_document,
        "issued_on",
        "roster period with assignments",
    ),
    (
        "lifecycle",
        "component_id",
        lifecycle_document,
        "issued_on",
        "component lifecycle statement with events",
    ),
    (
        "contract-profitability",
        "contract_id",
        contract_profitability_document,
        "issued_on",
        "contract margin statement with renewal inputs",
    ),
    (
        "competency-statement",
        "member_id",
        competency_statement_document,
        "issued_on",
        "member competency statement with gaps and history",
    ),
    (
        "yard-audit",
        "audit_id",
        yard_audit_document,
        "issued_on",
        "yard safety audit with checklist and actions",
    ),
    (
        "portal-grant",
        "grant_id",
        portal_grant_document,
        "issued_on",
        "portal access grant letter with access log",
    ),
    (
        "extension-request",
        "request_id",
        extension_request_document,
        "issued_on",
        "hire extension request with pricing and rechecks",
    ),
    (
        "experiment",
        "experiment_id",
        experiment_document,
        "issued_on",
        "pricing experiment with arm metrics and decision",
    ),
    (
        "dismantle-plan",
        "plan_id",
        dismantle_plan_document,
        "issued_on",
        "dismantle plan with strike sequence and recovery variance",
    ),
    (
        "renewal-case",
        "case_id",
        renewal_case_document,
        "issued_on",
        "insurance renewal case with quotes and decision",
    ),
    (
        "handover-record",
        "certificate_id",
        handover_record_document,
        "issued_on",
        "signed handover certificate record",
    ),
    (
        "design-check-signoff",
        "check_id",
        design_check_document,
        "issued_on",
        "independent design-check sign-off record",
    ),
    (
        "handover-pack",
        "hire_id",
        handover_pack_document,
        "issued_on",
        "handover pack manifest with hashes",
    ),
)


_DOCUMENT_ARGS = (
    ("--format", {"choices": ["text", "html"], "default": "text"}),
    ("--output", {"help": "save to this file (0600, numbered, audited)"}),
    ("--overwrite", {"action": "store_true"}),
    ("--date", {"help": "issue date, ISO YYYY-MM-DD (default: today)"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    *(
        (name, help_text, (id_arg(id_name), *_DOCUMENT_ARGS))
        for name, id_name, _builder, _date_kwarg, help_text in _BUILDERS
    ),
    (
        "handover",
        "handover certificate from an inspection",
        (int_arg("--inspection-id"), int_arg("--hire-id"), *_DOCUMENT_ARGS),
    ),
)


def _finish(db: Any, args: Any, actor: Any, document: Any) -> Any:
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


def _builder_handler(builder: Any, id_name: str, date_kwarg: str) -> Handler:
    def run(db: Any, args: Any, actor: Any) -> Any:
        issued_on = optional_date(args.date, "issue date")
        document = builder(db, getattr(args, id_name), **{date_kwarg: issued_on})
        return _finish(db, args, actor, document)

    return run


def _handover(db: Any, args: Any, actor: Any) -> Any:
    document = handover_certificate_document(
        db,
        inspection_id=args.inspection_id,
        hire_id=args.hire_id,
        issued_on=optional_date(args.date, "issue date"),
    )
    return _finish(db, args, actor, document)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    **{
        ("document", name): _builder_handler(builder, id_name, date_kwarg)
        for name, id_name, builder, date_kwarg, _help in _BUILDERS
    },
    ("document", "handover"): _handover,
}

register, register_reports, dispatch = cli_module(
    groups=(("document", "generated documents", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)

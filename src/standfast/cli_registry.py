"""The CLI command groups, in registration order.

Each module registers its subcommands on the main parser and answers
its own invocations in ``dispatch``, returning the shared ``NOT_HANDLED``
sentinel for anything else. Keeping the table here means adding a
command group touches this file and the new module, not the parser.

The registry is one ordered list of module names: the import block
and the module tuple used to restate the same names twice, in two
different orders, so adding a group meant editing both and keeping
them in step by eye. The names below are the registration order --
help order and dispatch order -- stated once.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType

_MODULE_NAMES = (
    "cli_system",
    "cli_core",
    "cli_ops",
    "cli_invoicing",
    "cli_quotes",
    "cli_design",
    "cli_yards",
    "cli_deliveries",
    "cli_purchasing",
    "cli_workshop",
    "cli_maintenance",
    "cli_certifications",
    "cli_compliance",
    "cli_permits",
    "cli_payroll",
    "cli_incidents",
    "cli_data",
    "cli_backup",
    "cli_stocktake",
    "cli_settings",
    "cli_analytics",
    "cli_documents",
    "cli_pricing",
    "cli_notifications",
    "cli_labour",
    "cli_planner",
    "cli_transfers",
    "cli_forecasting",
    "cli_contracts",
    "cli_assets",
    "cli_insurance",
    "cli_kits",
    "cli_tagged",
    "cli_credit",
    "cli_subcontractors",
    "cli_cross_hire",
    "cli_dispatch",
    "cli_sites",
    "cli_budgets",
    "cli_tenders",
    "cli_hp",
    "cli_environment",
    "cli_erection",
    "cli_extensions",
    "cli_experiments",
    "cli_gate",
    "cli_handover",
    "cli_supplier_reviews",
    "cli_intake",
    "cli_journal",
    "cli_kpi",
    "cli_report_builder",
    "cli_webhooks",
    "cli_training",
    "cli_testing",
    "cli_fleet",
    "cli_requests",
    "cli_simulation",
    "cli_optimisation",
    "cli_checklists",
    "cli_portal",
    "cli_tags",
    "cli_capacity",
    "cli_disputes",
    "cli_dismantle",
    "cli_weather",
    "cli_disposal",
    "cli_quality_audits",
    "cli_onboarding",
    "cli_programmes",
    "cli_waivers",
    "cli_loads",
    "cli_investigations",
    "cli_approvals",
    "cli_data_quality",
    "cli_roster",
    "cli_lifecycle",
    "cli_competency",
    "cli_yard_audits",
    "cli_telematics",
    "cli_renewals",
    "cli_welfare",
    "cli_design_checks",
    "cli_slotting",
    "cli_api",
)

CLI_MODULES: tuple[ModuleType, ...] = tuple(
    import_module(f"standfast.{name}") for name in _MODULE_NAMES
)

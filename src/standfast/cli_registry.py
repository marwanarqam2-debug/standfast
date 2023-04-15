"""The CLI command groups, in registration order.

Each module registers its subcommands on the main parser and answers
its own invocations in ``dispatch``, returning the shared ``NOT_HANDLED``
sentinel for anything else. Keeping the table here means adding a
command group touches this file and the new module, not the parser.
"""

from __future__ import annotations

from standfast import (
    cli_analytics,
    cli_assets,
    cli_backup,
    cli_certifications,
    cli_contracts,
    cli_core,
    cli_cross_hire,
    cli_data,
    cli_deliveries,
    cli_design,
    cli_documents,
    cli_forecasting,
    cli_incidents,
    cli_insurance,
    cli_invoicing,
    cli_labour,
    cli_maintenance,
    cli_notifications,
    cli_ops,
    cli_permits,
    cli_planner,
    cli_pricing,
    cli_purchasing,
    cli_quotes,
    cli_settings,
    cli_stocktake,
    cli_subcontractors,
    cli_system,
    cli_transfers,
    cli_workshop,
    cli_yards,
)

CLI_MODULES = (
    cli_system,
    cli_core,
    cli_ops,
    cli_invoicing,
    cli_quotes,
    cli_design,
    cli_yards,
    cli_deliveries,
    cli_purchasing,
    cli_workshop,
    cli_maintenance,
    cli_certifications,
    cli_permits,
    cli_incidents,
    cli_data,
    cli_backup,
    cli_stocktake,
    cli_settings,
    cli_analytics,
    cli_documents,
    cli_pricing,
    cli_notifications,
    cli_labour,
    cli_planner,
    cli_transfers,
    cli_forecasting,
    cli_contracts,
    cli_assets,
    cli_insurance,
    cli_subcontractors,
    cli_cross_hire,
)

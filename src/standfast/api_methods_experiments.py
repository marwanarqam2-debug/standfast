"""API methods for pricing experiments and dismantle plans.

Split at the round-36 seam, following the access table: each
subsystem group keeps its own method table so no module grows
past the size cap.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.dismantle import (
    add_step,
    create_plan,
    get_plan,
    list_plans,
    reverse_erection_steps,
    set_forecast,
)
from standfast.dismantle_lifecycle import (
    activate_plan,
    cancel_plan,
    complete_plan,
    complete_step,
    record_recovery,
    skip_step,
    start_step,
)
from standfast.dismantle_reports import dismantle_recovery, dismantle_summary
from standfast.experiment_lifecycle import (
    apply_experiment,
    cancel_experiment,
    conclude_experiment,
    preview_experiment_rate,
    record_outcome,
    start_experiment,
)
from standfast.experiment_reports import experiment_due, experiment_summary
from standfast.experiments import (
    assign_all_customers,
    assign_customer,
    create_experiment,
    get_experiment,
    list_experiments,
    preview_assignment,
)

m = bind_service

EXPERIMENT_METHODS: MethodTable = {
    "experiment.create": m(create_experiment, "record a pricing experiment"),
    "experiment.list": m(list_experiments, "pricing experiments"),
    "experiment.get": m(get_experiment, "one experiment with arm metrics"),
    "experiment.preview_assignment": m(
        preview_assignment, "hashed arm for a customer, writing nothing"
    ),
    "experiment.assign": m(assign_customer, "assign one customer by the stated hash"),
    "experiment.assign_all": m(assign_all_customers, "assign every non-closed customer"),
    "experiment.start": m(start_experiment, "start a draft experiment"),
    "experiment.cancel": m(cancel_experiment, "cancel a draft or running experiment"),
    "experiment.preview_rate": m(
        preview_experiment_rate, "both arms' rates for a component, preview only"
    ),
    "experiment.outcome": m(record_outcome, "record an outcome on the assigned arm"),
    "experiment.conclude": m(conclude_experiment, "segregated conclusion with decision"),
    "experiment.apply": m(apply_experiment, "explicitly apply an adopted experiment"),
    "experiment.due": m(experiment_due, "running experiments past their window"),
    "experiment.summary": m(experiment_summary, "experiment summary"),
    "dismantle.create": m(create_plan, "record a dismantle plan with recovery snapshot"),
    "dismantle.list": m(list_plans, "dismantle plans"),
    "dismantle.get": m(get_plan, "one plan with steps and recovery variance"),
    "dismantle.step_add": m(add_step, "add a strike step to a draft plan"),
    "dismantle.reverse_erection": m(
        reverse_erection_steps, "strike steps reversing the erection sequence"
    ),
    "dismantle.forecast": m(set_forecast, "set a recovery forecast within issued"),
    "dismantle.activate": m(activate_plan, "activate a weighted draft plan"),
    "dismantle.step_start": m(start_step, "start a strike step"),
    "dismantle.step_complete": m(complete_step, "complete a strike step"),
    "dismantle.step_skip": m(skip_step, "skip a strike step with a reason"),
    "dismantle.recovery": m(record_recovery, "record recovered, damaged and lost units"),
    "dismantle.complete": m(complete_plan, "complete a fully recorded plan"),
    "dismantle.cancel": m(cancel_plan, "cancel a draft or active plan"),
    "dismantle.recovery_report": m(dismantle_recovery, "recovery variance worst first"),
    "dismantle.summary": m(dismantle_summary, "dismantle summary"),
}

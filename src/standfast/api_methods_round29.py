"""Round-29 JSON-RPC methods: programmes, waivers, load checks.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged. Declarations bind from service
signatures via ``bind_service``.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.load_checks import (
    get_load_check,
    list_load_checks,
    load_check_summary,
    record_load_check,
)
from standfast.programme_phases import (
    add_phase,
    cancel_phase,
    complete_phase,
    link_phase_hire,
    link_phase_job,
    reschedule_phase,
    start_phase,
)
from standfast.programme_schedule import (
    add_dependency,
    critical_path,
    programme_timeline,
    remove_dependency,
    slippage_report,
)
from standfast.programmes import (
    activate_programme,
    cancel_programme,
    complete_programme,
    create_programme,
    get_programme,
    list_programmes,
)
from standfast.waiver_claims import record_claim, waiver_exposure_report, waiver_income_report
from standfast.waivers import (
    archive_product,
    attach_waiver,
    cancel_waiver,
    create_product,
    get_waiver,
    list_products,
    list_waivers,
)

m = bind_service

ROUND29_METHODS: MethodTable = {
    "programme.create": m(create_programme, "create a draft programme"),
    "programme.list": m(list_programmes, "list programmes"),
    "programme.get": m(get_programme, "one programme with phases", rename={"programme_id": "id"}),
    "programme.activate": m(
        activate_programme, "activate a programme", rename={"programme_id": "id"}
    ),
    "programme.complete": m(
        complete_programme, "complete a programme", rename={"programme_id": "id"}
    ),
    "programme.cancel": m(cancel_programme, "cancel a programme", rename={"programme_id": "id"}),
    "programme.phase_add": m(add_phase, "add a planned phase"),
    "programme.phase_reschedule": m(
        reschedule_phase, "move a planned phase", rename={"phase_id": "id"}
    ),
    "programme.phase_start": m(start_phase, "start a phase", rename={"phase_id": "id"}),
    "programme.phase_complete": m(complete_phase, "complete a phase", rename={"phase_id": "id"}),
    "programme.phase_cancel": m(cancel_phase, "cancel a phase", rename={"phase_id": "id"}),
    "programme.phase_link_hire": m(
        link_phase_hire, "link executing hire", rename={"phase_id": "id"}
    ),
    "programme.phase_link_job": m(link_phase_job, "link executing job", rename={"phase_id": "id"}),
    "programme.depend": m(
        add_dependency, "add a phase dependency (cycles refused)", rename={"phase_id": "id"}
    ),
    "programme.undepend": m(
        remove_dependency, "remove a phase dependency", rename={"phase_id": "id"}
    ),
    "programme.critical_path": m(
        critical_path, "critical path and float", rename={"programme_id": "id"}
    ),
    "programme.slippage": m(slippage_report, "forecast finish vs target"),
    "programme.timeline": m(programme_timeline, "live phases by site"),
    "waiver.product_create": m(create_product, "create a waiver product"),
    "waiver.product_list": m(list_products, "list waiver products"),
    "waiver.product_archive": m(
        archive_product, "archive a waiver product", rename={"product_id": "id"}
    ),
    "waiver.attach": m(attach_waiver, "attach cover to a hire"),
    "waiver.list": m(list_waivers, "list hire waivers"),
    "waiver.get": m(get_waiver, "one waiver with claims", rename={"waiver_id": "id"}),
    "waiver.claim": m(record_claim, "record a damage claim", rename={"waiver_id": "id"}),
    "waiver.cancel": m(cancel_waiver, "cancel unclaimed cover", rename={"waiver_id": "id"}),
    "waiver.income": m(waiver_income_report, "premiums, offsets and net"),
    "waiver.exposure": m(waiver_exposure_report, "remaining cover by customer"),
    "load_check.record": m(record_load_check, "run and record a load check"),
    "load_check.list": m(list_load_checks, "list load checks"),
    "load_check.get": m(get_load_check, "one load check", rename={"load_check_id": "id"}),
    "load_check.summary": m(load_check_summary, "pass/fail position"),
}

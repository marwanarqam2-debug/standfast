"""API methods for portal access, telematics, design library and extensions.

Split from :mod:`standfast.api_methods_operations` at the round-34
seam: that table reached the module-size cap, and access/telemetry
methods form one coherent group of their own.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.design_templates import archive_template as archive_design_template
from standfast.design_templates import create_template as create_design_template
from standfast.design_templates import get_template as get_design_template
from standfast.design_templates import instantiate_template, template_usage
from standfast.design_templates import list_templates as list_design_templates
from standfast.extension_reports import extension_ageing, extension_summary
from standfast.extensions import (
    apply_extension_request,
    approve_extension_request,
    create_extension_request,
    get_extension_request,
    list_extension_requests,
    reject_extension_request,
    withdraw_extension_request,
)
from standfast.portal_access import (
    check_access,
    create_grant,
    get_grant,
    list_grants,
    revoke_grant,
)
from standfast.portal_access_reports import access_log, access_summary, expiring_grants
from standfast.telematics import list_pings, record_ping
from standfast.telematics_import import import_pings_csv
from standfast.telematics_reports import idle_report, journeys, telematics_summary

m = bind_service

ACCESS_METHODS: MethodTable = {
    "portal_grant.create": m(create_grant, "grant a contact portal sections"),
    "portal_grant.list": m(list_grants, "portal access grants"),
    "portal_grant.get": m(get_grant, "one grant with access log", rename={"grant_id": "id"}),
    "portal_grant.revoke": m(revoke_grant, "revoke a grant", rename={"grant_id": "id"}),
    "portal_grant.check": m(check_access, "check and log grant access", rename={"grant_id": "id"}),
    "portal_grant.expiring": m(expiring_grants, "grants expiring in a window"),
    "portal_grant.access_log": m(access_log, "portal access log"),
    "portal_grant.access_summary": m(access_summary, "portal access summary"),
    "telematics.ping_record": m(record_ping, "record a vehicle ping"),
    "telematics.import_csv": m(import_pings_csv, "import telematics CSV content"),
    "telematics.list": m(list_pings, "vehicle pings"),
    "telematics.journeys": m(journeys, "reconstructed journeys"),
    "telematics.idle": m(idle_report, "idling minutes per vehicle"),
    "telematics.summary": m(telematics_summary, "ping coverage and staleness"),
    "design_template.create": m(create_design_template, "template from a finalised design"),
    "design_template.list": m(list_design_templates, "design library templates"),
    "design_template.get": m(
        get_design_template, "one template with uses", rename={"template_id": "id"}
    ),
    "design_template.instantiate": m(
        instantiate_template, "new draft design from a template", rename={"template_id": "id"}
    ),
    "design_template.archive": m(
        archive_design_template, "archive a template", rename={"template_id": "id"}
    ),
    "design_template.usage": m(template_usage, "template usage statistics"),
    "extension.create": m(create_extension_request, "record a hire extension request"),
    "extension.list": m(list_extension_requests, "hire extension requests"),
    "extension.get": m(get_extension_request, "one extension request", rename={"request_id": "id"}),
    "extension.approve": m(
        approve_extension_request, "approve an extension request", rename={"request_id": "id"}
    ),
    "extension.reject": m(
        reject_extension_request, "reject an extension request", rename={"request_id": "id"}
    ),
    "extension.withdraw": m(
        withdraw_extension_request, "withdraw an extension request", rename={"request_id": "id"}
    ),
    "extension.apply": m(
        apply_extension_request, "apply an approved extension request", rename={"request_id": "id"}
    ),
    "extension.ageing": m(extension_ageing, "pending extension requests oldest first"),
    "extension.summary": m(extension_summary, "extension request summary"),
}

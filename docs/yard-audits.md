# Yard safety audits

A yard audit is a scheduled walk of one yard against a checklist,
with hazards recorded where checks fail and corrective actions
owned, dated and verified by someone other than the person who did
the work (migration 62). It is the yard counterpart of the
internal quality audit: quality audits examine records and scopes,
yard audits examine the physical yard.

## Lifecycle

`yard-audit schedule --yard-id ID --auditor NAME --scheduled-on
DATE` creates an audit (reference `YA-000001` style) with the
standard ten-item checklist — housekeeping, stacking, racking,
forklift routes, pedestrian routes, loading, quarantine, fire
exits (critical severity), lighting and signage — unless
`--no-standard-checklist` is given and items are added by hand
with `yard-audit item-add`. Audits move `scheduled ->
in_progress -> completed`, or `cancelled` with a reason from
either live state.

`yard-audit item-answer ITEM_ID --outcome pass|fail|na` records
each check. A fail must name the hazard; an action owner and due
date go together or not at all, and only a fail may carry an
action. Once an action is completed or verified the item can no
longer be re-answered — the record of what was found stands.

## Actions and segregation

`yard-audit action-complete ITEM_ID --completed-on DATE` closes
the work; `yard-audit action-verify ITEM_ID --verified-on DATE`
verifies it. The verifier must differ from both the completer and
the auditor, in the service and in the schema, and dates must run
in order. `yard-audit actions [--as-of DATE]` lists unverified
actions oldest due first with overdue flagged.

## Scoring and trend

Completing an audit refuses while items are pending (naming the
areas) or the checklist is empty. The frozen `score_bp` is pass
over pass plus fail in basis points, half-up; not-applicable items
leave the denominator, and an audit with no applicable items
scores `null`, never a fake zero or hundred. `report
yard-audit-trend` shows frozen scores by yard and month with the
average over scored audits only; `yard-audit summary` gives status
counts, outcome and severity counts, pass rate and open/overdue
actions.

## Wiring

Audits and items are exported, counted in metrics (`yard_audits`
section) and KPIs (`yard_audit_actions_overdue`), checked by the
doctor (completed audits fully answered, verification segregated
from the auditor), reminded by `notify yard-audit-reminders`
(overdue actions, weekly dedupe, record only), exposed over the
local API (`yard_audit.*`), and printable with
`document yard-audit AUDIT_ID`.

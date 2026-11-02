# Independent design checks

A design check is an independent review of a saved design by
someone who did not design it. The checker is named when the
check is opened, findings are raised against geometry, loads,
ties, access, materials or documentation, and the verdict is
derived from the findings still open at decision time — it is
never typed in freehand. Migration 72.

```bash
standfast design-check open --design-id 1 --checker bea
standfast design-check finding-add --check-id 1 \
    --severity minor --category documentation \
    --description "revision not cited"
standfast design-check decide 1 --summary "sound"
standfast document design-check-signoff 1
standfast notify design-check-reminders
```

## Rules

- The designer is snapshotted from the design's creator. The
  checker must be a different person, compared
  case-insensitively (`design_check_not_independent`). A
  superseded design cannot be checked
  (`design_check_superseded` — check the current revision),
  and only one check per design is open at a time
  (`design_check_open_exists`).
- Only the named checker raises findings
  (`design_check_finding_actor`) and only the checker decides
  (`design_check_decide_actor`). Severities are info, minor,
  major and critical.
- The checker cannot resolve their own finding
  (`design_finding_resolve_segregated`) — resolution is
  someone else confirming the fix. The checker may instead
  accept a non-critical finding with stated grounds. A
  critical finding can never be accepted
  (`design_finding_critical_accept`, also a schema check):
  it is resolved or the check fails. Findings settle only
  while the check is open.
- Deciding derives the verdict: `fail` (status `rejected`)
  when the checker passes `--fail` or any critical finding is
  still open; an open major finding blocks sign-off
  (`design_check_major_open`) unless the checker is failing
  the design; open minor/info findings give
  `pass_with_comments`; otherwise `pass`. A summary is
  required either way.
- Cancellation needs a reason and keeps the record. The
  sign-off document prints designer and checker separately,
  every finding with its state, and — for an open or
  cancelled check — plainly that it is not a sign-off.

## Reports and wiring

`report design-check-summary` counts checks by status, open
critical findings, checks open more than 14 days, and final
designs with no signed-off check. Reminders queue checks
open more than fourteen days once per ISO week; nothing is
sent anywhere. Export carries `design_checks` and
`design_check_findings`; doctor checks independence, verdict
coherence and that no critical finding was accepted; metrics
count open critical findings, stale checks and unchecked
finals, with the `design_checks_open_over_14_days` KPI.
API: `design_check.open`, `design_check.list`,
`design_check.get`, `design_check.finding_add`,
`design_check.finding_resolve`, `design_check.decide`,
`design_check.cancel`, `design_check.summary`.

A check is a record of independent review, not structural
certification; the design take-off itself remains an
estimating aid (see design.md).

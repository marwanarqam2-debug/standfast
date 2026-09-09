# Handover certificates

A handover certificate is the signed record that a scaffold was
handed to the client in a stated state: who issued it, in what
role, who received it, in what role, what the scaffold tag said,
and what the latest inspection found. It is gated on that tag
and inspection state at issue, and its expiry is the inspection
cycle's next due date — a certificate cannot outlive the
inspection behind it. Migration 71.

```bash
standfast handover draft --hire-id 1
standfast handover issue 1 --issuer-name "Sam Scaffolder" \
    --issuer-role supervisor --receiver-name "Rita Client" \
    --receiver-role site_manager --issued-on 2026-12-03
standfast handover live --hire-id 1
standfast handover expiring --within-days 7
standfast handover revoke 1 --reason "structure altered"
standfast notify handover-reminders
standfast document handover-record 1
```

## Rules

- A draft can only be opened for a live hire (reserved or on
  hire, `handover_hire_not_live`). A named tag must belong to
  that hire and still be active.
- Issue refuses, with a typed code each time, when: issuer and
  receiver are the same person, case-insensitively
  (`handover_same_signatory`); acceptance predates issue
  (`handover_accepted_before_issue`); no inspection exists on or
  before the issue date (`handover_no_inspection`); the latest
  inspection failed (`handover_inspection_failed`) or its next
  due date has passed (`handover_inspection_overdue`); the
  derived tag colour is red, with the reasons named
  (`handover_tag_red`); a named tag disagrees with the derived
  colour, so it must be reassessed first
  (`handover_tag_stale`); or another live issued certificate
  already covers the hire (`handover_already_issued`).
- Issuer roles are scaffolder, supervisor, inspector or
  manager; receiver roles are client, principal_contractor,
  site_manager or tenant. Anything else is refused, never
  coerced.
- Issue snapshots the tag colour, the inspection and its
  result. Later reassessment or re-inspection does not rewrite
  the signed record. `expires_on` is the inspection's
  `next_due_date`; expiry is derived (`derived_status` becomes
  `expired`), never swept by a background job.
- Revocation keeps the record, needs a reason, and cannot
  predate issue. A revoked or expired certificate prints that
  state plainly in its document; it is never presented as live.

## Reports and wiring

`report handover-summary` counts certificates by derived
state and on-hire hires without a live certificate.
`handover list` and `show` decorate each certificate with its
derived status and days to expiry; `live` states the hire's
live certificate or its absence; `expiring` lists issued
certificates inside a window, soonest first. Reminders queue
certificates expiring inside seven days, or already expired,
once per ISO week; nothing is sent anywhere. Export carries
`handover_certificates`; doctor checks tag, inspection and
expiry coherence and one live certificate per hire; metrics
count expired, expiring and amber certificates and on-hire
hires without a live certificate, with the
`handovers_expired_live` KPI. API: `handover.draft`,
`handover.list`, `handover.get`, `handover.issue`,
`handover.revoke`, `handover.live`, `handover.expiring`.

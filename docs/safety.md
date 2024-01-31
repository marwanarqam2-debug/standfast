# Crew certification, permits, RAMS and incidents

Standfast records who is carded for what, which permits and risk
assessments authorise work, and what went wrong when it did. The
design rule throughout: enforcement is explicit and opt-in per yard,
existing bookings are grandfathered, and every refusal names the
gap so the fix is obvious.

## Certification types and requirements

A certification type is a kind of card with a validity in whole
months (`null` validity never expires). Migration 8 seeds the
standard types — `SCAFFOLDER`, `ADVANCED_SCAFFOLDER`,
`WORKING_AT_HEIGHT`, `SCAFFOLD_INSPECTOR`, `DRIVING_LICENCE`,
`FIRST_AID`, `MANUAL_HANDLING`, `HARNESS_INSPECTION` — and a yard
adds its own for client- or jurisdiction-specific cards:

```bash
standfast --actor sam certification-type add \
    --code CONFINED-SPACE --name "Confined space entry" --validity-months 24
standfast certification-type list
```

A requirement says members in a role need a type for a job kind.
Either side may be omitted, meaning "any": a role-only requirement
applies on every job kind, a kind-only one to every role on that
kind. Requirements are data, not code, because jurisdictions and
clients differ — and a yard that has not configured them yet must
not find its diary refusing every job. **With no requirements
configured, every crew is eligible.** Install the usual matrix in
one audited, idempotent step, then adjust:

```bash
standfast --actor sam certification-requirement install-standard
standfast certification-requirement list --job-kind erect --role scaffolder
standfast --actor sam certification-requirement add \
    --code FIRST_AID --role supervisor
```

The standard matrix (22 rows): erect, dismantle and repair require
`SCAFFOLDER` and `WORKING_AT_HEIGHT` for supervisors, advanced
scaffolders and scaffolders; inspect requires `SCAFFOLD_INSPECTOR`
for supervisors and advanced; deliver and collect require
`DRIVING_LICENCE` for drivers. Labourers carry no standard
requirement — they are supervised rather than carded — so a yard
that cards everyone adds its own rows.

## Cards: grant, renew, revoke, expiry

```bash
standfast --actor sam certification grant --member-id 2 \
    --code WORKING_AT_HEIGHT --issued-on 2026-01-15 \
    --issuer HeightSafe --reference WAH-123
standfast --actor sam certification renew 7 --issued-on 2029-01-10
standfast --actor sam certification revoke 7 --reason "withdrawn by issuer"
standfast certification list --crew-id 1 --status expiring
standfast report expiring-certifications --within-days 90
```

Expiry arithmetic is calendar months. `add_months` clamps the day to
the target month's length (31 January + 1 month = 28 February, 29 in
a leap year; 29 February + 12 months = 28 February). A card issued
on D with validity M months is valid through the day *before* the
M-month anniversary: issued 15 January 2026 for 12 months, the last
valid day is 14 January 2027. Month-end issue clamps first: issued
31 January for one month, the anniversary clamps to 28 February and
the last valid day is 27 February. An explicit `--expires-on` (the
date printed on the card) always wins. Driving licence categories
go in `--category` (for example `C+E`).

Status is derived as of a date, never stored: `revoked`,
`not_yet_valid`, `expired`, `expiring` (within 30 days inclusive)
or `valid`. Renewal creates a new card linked to the old one; the
old card keeps covering the dates it covered, so historical
eligibility answers stay true. A revoked card cannot be renewed —
grant afresh. Deactivating a type refuses new grants while existing
cards stay readable.

## Eligibility and the diary

```bash
standfast certification eligibility --crew-id 1 \
    --job-kind erect --date 2026-02-02
```

For each active member, every requirement matching the job kind and
the member's role must be met by a card covering the date: issued on
or before it, expiring on or after it (or never), and not revoked on
or before it. Gaps are named per member, card and reason —
`missing`, `expired` (with the date), `not_yet_valid`, `revoked`.

Scheduling and rescheduling run the same check inside the diary
transaction and refuse an ineligible crew with every gap named
(`crew_not_eligible`). Jobs already in the diary are grandfathered:
they are never re-checked retrospectively, and starting one does not
re-run eligibility. Only new or moved work must comply — which is
also what happens the day a yard installs its matrix.

## Training

Training is evidence, not a card: completing a course never grants a
certification by itself, and eligibility ignores training records.
A record may name the type it supports and carry its own refresher
expiry; the card is granted separately when the issuer issues it.

```bash
standfast --actor sam training record --member-id 2 \
    --title "Working at height refresher" --completed-on 2026-01-10 \
    --result pass --code WORKING_AT_HEIGHT --expires-on 2029-01-09
standfast training expiring --within-days 90
```

Courses, sessions and bookings plan the training itself. A course
may name the certification type it supports and a validity in
months; sessions have a capacity, bookings beyond it waitlist in
order, and cancelling a booked place promotes the waitlist head in
the same transaction. A member cannot be booked into overlapping
sessions, and a past session cannot be booked. Completing a
session records every booked member's result atomically --
attended members get a training record with the course expiry --
and grants certification cards only when `--grant-certifications`
is explicit and the member passed: attendance alone still never
grants a card. The training matrix (`training matrix`) shows each
member against each required card type -- valid, expiring (within
`training.warning_days`, default 90), expired, not yet valid,
revoked or missing -- with their latest training and next booked
session, so gaps can be booked before they bite.

## Permits to work

A permit attaches to a hire, a site and/or a job (at least one; the
context must exist and agree) and moves `pending -> approved`, with
`cancelled` (never approved) and `revoked` as terminal exits
carrying a reason. `expired` is derived from the expiry date.
Approving an already-expired permit is refused.

```bash
standfast --actor sam job schedule --kind repair --date 2026-02-02 \
    --start 08:00 --end 12:00 --customer-id 1 --site-id 1 \
    --permit-required
standfast --actor sam permit create --kind working_at_height \
    --issued-on 2026-01-20 --expires-on 2026-02-20 --job-id 1
standfast --actor sam permit approve 1 --date 2026-01-21
standfast report permit-expiry --within-days 30
```

A job flagged `--permit-required` cannot start without an approved
permit covering its scheduled date that references the job itself or
its hire. A site-only permit is a record for the site file; it does
not by itself authorise a job, because it names no work. The refusal
names what was found (`PERMIT-000002 is pending`, `... is expired`).
Unflagged jobs — including every booking from before migration 8 —
start exactly as before.

## Risk assessments (RAMS)

Hazards are rows scored on a 5×5 matrix: likelihood 1 (rare) to 5
(almost certain) times severity 1 (negligible) to 5 (catastrophic),
before controls and residually after them. Bands: 1–4 `low`, 5–9
`medium`, 10–15 `high`, 16–25 `extreme`. Residual score may not
exceed the initial score — controls that make things worse are a
data error. The assessment's residual risk score is its worst
hazard's residual.

```bash
standfast --actor sam risk-assessment create \
    --title "Erect facade scaffold" --assessor "Jo Mercer" \
    --assessed-on 2026-01-20 --site-id 1 --review-due-on 2026-07-20 \
    --hazard "Fall from height:3:5:1:5:Harness clipped to ledger" \
    --hazard "Dropped fitting:3:4:2:3:Exclusion zone, tool lanyards"
standfast --actor "Pat Doyle" risk-assessment approve 1
standfast --actor sam risk-assessment review 1 \
    --date 2026-02-01 --review-due-on 2026-08-01
```

The hazard shorthand is
`name:likelihood:severity:residual-likelihood:residual-severity:controls`;
controls may contain colons, the name may not.

Lifecycle: `draft -> approved -> superseded`. Hazards are editable
only in draft. Approval is segregated — the approver must not be
the assessor, enforced in the service and in the schema — an
assessment with no hazards approves nothing, and one whose residual
risk is still `extreme` (16+) cannot be approved at all: the work
is re-planned, not signed off. Creating a successor with
`--supersedes-id` and approving it supersedes the predecessor in
the same transaction; until then the predecessor stays approved.

A job flagged `--rams-required` cannot start without an approved
assessment referencing the job or its hire, assessed on or before
the job date and not past its review due date.

## Incidents and corrective actions

Severity runs `near_miss`, `minor`, `moderate`, `major`, `fatal`.
A near miss injures nobody and loses no time — the schema enforces
that coherence, so record the injury severity instead. Lost days
require the lost-time flag. Incidents move
`open -> investigating -> closed`; closing requires a root cause
and no corrective action still open. Closed is terminal.

```bash
standfast --actor sam incident record --occurred-on 2026-02-02 \
    --severity moderate --description "Sprained ankle descending ladder" \
    --reported-by "Jo Mercer" --site-id 1 --injured-member-id 2 \
    --lost-time --lost-days 3
standfast --actor sam corrective-action add --incident-id 1 \
    --description "Ladder briefing for all crews" \
    --owner "Jo Mercer" --due-on 2026-02-09
standfast report overdue-actions
standfast --actor sam corrective-action complete 1 --date 2026-02-08
standfast --actor sam incident status 1 closed \
    --root-cause "Wet rungs; anti-slip strips fitted" --date 2026-02-10
```

Corrective actions have an owner and a due date; overdue is
derived. The incident-rate report counts by severity and month and,
when completed jobs give a denominator, expresses rates per 100,000
crew-hours:

```bash
standfast report incident-rate --from 2026-01-01 --to 2026-12-31
```

The denominator is crew-hours from completed jobs in the period —
diary duration multiplied by the crew's currently active member
count. That is an approximation (planned windows, not timesheets;
membership as it stands now), so the report states its basis, and
when no completed job gives a denominator the rates are `null`
rather than a fabricated number. Counts are always exact.

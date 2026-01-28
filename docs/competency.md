# Training competency matrix

Standfast records what each crew role must be able to do, what each
member has actually been assessed at, and where the gaps are
(migration 61). Requirements are configured data: with no
requirements defined there are no gaps, so defining the matrix is
the moment enforcement begins and existing crews are grandfathered
until then.

## Levels

Three levels, deliberately coarse so assessors can defend them:

| Level | Name | Meaning |
|---|---|---|
| 1 | awareness | Knows the subject; works supervised |
| 2 | practitioner | Works unsupervised to the standard |
| 3 | advanced | Can supervise and assess others |

## Requirements and assessments

`competency requirement-set --role ROLE --course-code CODE
--required-level N` states that everyone in a role (supervisor, advanced,
scaffolder, labourer, driver) must hold a training
course at a level. Re-stating a requirement updates it in place and
audits the previous level; `requirement-remove` deletes it.

`competency assess --member-id ID --course-code CODE --level N
--assessed-on DATE --assessor NAME [--expires-on DATE]
[--evidence TEXT]` appends an assessment. Assessments are
append-only history: a reassessment is a new row, never an edit.
The latest assessment per member and course is the held level; an
expired assessment holds nothing, and the expiry day itself still
holds. Assessing an inactive member, or an expiry before the
assessment date, is refused.

## Gaps, expiry and booking suggestions

`competency gaps [--as-of DATE]` (also `report competency-gaps`)
evaluates every active member against every requirement for their
role. Each cell is `met`, `below_level`, `expired` or `missing`,
with the held and required levels, the gap in levels, and the next
booked session when one exists. The headline `met_rate_bp` is
basis points, half-up, and `null` when there are no cells.

`competency expiry [--within-days N]` forecasts load-bearing
assessments expiring inside the window, by month. Only the latest
assessment counts — an older one expiring is history, not a coming
gap — and `creates_gap` flags expiries that drop a member below
their role requirement.

`competency suggestions` proposes one draft training session per
course with unbooked gaps. `competency apply-suggestions
--starts-on DATE` creates those sessions as drafts and books the
cohort onto them; a member who cannot be booked is named in
`skipped` with the reason and the rest still book. Draft sessions
(`training session-add --draft`, `training session-publish ID`)
record a planned cohort without confirming the date: bookings are
allowed, completion is not, and publishing a past-dated draft is
refused.

## Wiring

Competency requirements and assessments are exported, counted in
metrics (`competency` section) and KPIs
(`competency_assessments_expiring_90_days`), checked by the doctor
(requirements name active courses), reminded by
`notify competency-reminders` (expiries within 90 days that open a
gap, weekly dedupe, record only), exposed over the local API
(`competency.*`), and printable as a per-member statement
(`document competency-statement MEMBER_ID`).

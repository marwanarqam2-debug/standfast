# Site operations

## Inductions

```
standfast induction record --site-id 4 --member-id 5 \
    --inducted 2026-01-05 --expires 2026-07-05 --by "Site manager"
standfast induction list --site-id 4
standfast induction check-crew --site-id 4 --crew-id 2 --date 2026-03-02
standfast induction revoke 1 --on 2026-03-03 --reason "left site"
standfast induction renew 2 --expires 2027-03-02 --by "Site manager"
standfast report induction-expiry --within-days 30
```

An induction clears a named crew member for a named site until its
expiry date. Overlapping inductions for the same person and site are
refused. `check-crew` names every active crew member without a valid
induction on the date, distinguishing *never inducted* from
*expired*.

## Access items

Keys, fobs, permits and passes are registered to a site, issued to a
crew member with an optional due-back date, returned, or recorded
lost:

```
standfast access register --site-id 4 --kind key --label "Gate key 3"
standfast access issue 1 --member-id 5 --on 2026-03-02 --due-back 2026-03-06
standfast access return 1 --on 2026-03-05
standfast access lost 2 --on 2026-03-04 --reason "dropped in the mud"
standfast report access-overdue
```

An issued item cannot be issued again until returned; a returned item
cannot then be lost; overdue items are derived from the due-back
date, never stored.

## Toolbox talks and site diary

```
standfast toolbox record --date 2026-03-02 --topic "Working at height" \
    --presenter Jo --attendees 5,6 --site-id 4 --job-id 9
standfast diary add --site-id 4 --date 2026-03-02 --category progress \
    --entry "First lift complete" --hire-id 3 --job-id 9
standfast diary list --site-id 4
```

Talks require at least one attendee; diary entries can link the hire
and job they describe, and mismatched site links are refused.

## Weather delays

```
standfast weather record --job-id 9 --date 2026-03-02 \
    --condition wind --lost-minutes 120
standfast report weather-delays --from 2026-03-01 --to 2026-03-31
```

Each delay carries a reschedule suggestion — extend the day by the
lost minutes when they fit, otherwise move to the next day at the
original times. It is a suggestion for the planner; nothing moves
automatically.

## Snagging

```
standfast snag raise --hire-id 3 --title "Toe board missing" \
    --on 2026-03-02 --severity major --due 2026-03-05
standfast snag start 1 --on 2026-03-02
standfast snag rectify 1 --on 2026-03-03 --notes "fitted"
standfast snag verify 1 --on 2026-03-04
standfast report snags
```

Snags run open → in progress → rectified → verified, with rejection
(reason required) and reopening. Verification is segregated: whoever
rectified a snag cannot verify it, in the service and in the schema.

## Customer data pack

```
standfast document customer-pack 2
standfast document customer-pack 2 --output pack.html --format html
```

One document with the customer's active hires, inspections due within
14 days, open snags, open invoices and balance, framework contracts
current crew inductions on their sites and those members' current
certifications. It is generated to hand
over or file; Standfast never sends it.

## Settings

`sites.require_inductions` (default `0`) switches on the scheduling
gate: with it set to `1`, scheduling or rescheduling a job refuses a
crew whose active members lack a valid induction for the job's site
on that date, naming every gap. Off by default so existing diaries
are grandfathered; only new or moved work must comply.

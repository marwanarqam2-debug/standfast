# Tenders and bid/no-bid scoring

A tender is a bid opportunity: a customer, a deadline, an estimated
value and a win probability in basis points. It moves
draft → submitted → won/lost, or is withdrawn from draft/submitted.

```
standfast tender create --customer-id 3 --title "Tower A scaffold" \
    --deadline 2026-05-01 --estimated-value 85000.00 --win-probability-bp 4000
standfast tender checklist-defaults 1
standfast tender checklist-score 1 --criterion "expected margin" --score 4
standfast tender show 1
standfast tender submit 1 --submitted-on 2026-04-28
standfast tender decide 1 --outcome lost --decided-on 2026-05-20 \
    --loss-reason "price"
standfast report tender-pipeline
standfast report tender-deadlines --within-days 14
standfast report tender-win-loss
```

The record is not allowed to be vague: submitting after the deadline
is refused, deciding requires the decision date (not before the
submission date), and losing requires a reason. Estimates — value,
probability, deadline — can be revised while the tender is live;
once decided they are history and stop changing, so win/loss analysis
compares what was believed at the time.

## Bid/no-bid checklist

Criteria are weighted 1–10 and scored 0–5. `checklist-defaults`
installs the standard set (expected margin, crew and stock capacity,
customer relationship, technical risk, competition intensity, payment
terms); add your own with `checklist-add`. The assessment on
`tender show` is the weighted score in basis points of the maximum,
with a documented recommendation: at least 7000 bp **bid**,
5000–6999 **marginal**, below 5000 **no_bid**. An incomplete
checklist has no recommendation — a partial score presented as a
verdict would be a quiet default, so unscored items stay visibly
unscored.

## Pipeline, deadlines and conversion

The pipeline report totals open (draft/submitted) tenders gross and
probability-weighted — estimated value × win probability, half-up
per tender — and flags open tenders already past their deadline.
`tender-deadlines` lists what falls due within a window, overdue
included and flagged. Deadline reminders can be queued to the
notification outbox at 14/7/1 days out, plus one overdue reminder:

```
standfast notify install-defaults
standfast notify tender-reminders --as-of 2026-04-20
```

Reminders go to the company email setting, are idempotent per stage,
and are record-only like every notification: nothing is sent.

A live or won tender converts to exactly one draft quote pricing it:

```
standfast tender convert 1 --valid-until 2026-05-15 \
    --hire-start 2026-06-01 --hire-end 2026-06-15
```

The hire period and quote validity are supplied explicitly — they are
commercial decisions the tender record does not contain, so they are
never invented from the deadline. The quote carries the tender
reference in its notes, and a second conversion is refused.

## Win/loss analysis

`report tender-win-loss` gives counts and estimated values by status,
the win rate over decided tenders, won vs lost value, the average
win probability recorded for won vs lost tenders (calibration: if
lost tenders averaged 8000 bp, the probabilities are optimism, not
estimates), and loss reasons counted. With no decided tenders the
win rate is `null`, not zero.

`document tender-bid ID` renders the checklist, assessment and
weighted value as a numbered internal document for the tender file
(text/HTML/JSON, record only).

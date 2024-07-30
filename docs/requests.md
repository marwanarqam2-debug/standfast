# Customer service requests

A service request records what the customer asked for — extend a
hire, off-hire it, inspect it, repair something, collect it —
before anyone acts, with an SLA due date frozen at creation.
Conversion turns the request into the real work and links the
outcome, so ageing and SLA reports show both the ask and what
became of it.

## Kinds, priorities and SLA targets

Kinds are a closed list: `extend`, `off_hire`, `inspection`,
`repair`, `collection`, `other`. Default SLA targets in calendar
days from the requested date are 2 for extend, 3 for repair, 5
for off-hire, collection and other, and 7 for inspection.
Priority scales the target: urgent halves it (rounded up), high
takes three quarters, low doubles it. `--sla-days` overrides the
target for one request. The computed due date is stored on the
record; later target changes never rewrite history.

An extend request must name the hire and the date to extend to.
A request naming a hire or site belonging to another customer is
refused; the site defaults from the hire when not given.

```bash
python -m standfast --db yard.db --actor sam request add \
  --customer-id 1 --kind repair --title "Bent guardrail" \
  --hire-id 1 --priority urgent --requested-on 2026-12-25
python -m standfast --db yard.db --actor sam request list --status new
python -m standfast --db yard.db --actor sam request show 1
```

## Workflow and conversion

Requests move `new` → `triaged` → `scheduled` → `completed`, or
end `cancelled` / `rejected` with a recorded reason. Terminal
states are final.

Conversion is where the request becomes work. An extend request
applies the hire extension variation and completes. Inspection,
repair, collection and off-hire requests schedule a job of the
mapped kind (`inspect`, `repair`, `collect`, `dismantle`) and
move to `scheduled`; an `other` request needs an explicit
`--job-kind`. A request converts once — a second conversion is
refused. Completing the job does not auto-complete the request:
the outcome is recorded explicitly so SLA measurement stays
honest.

```bash
python -m standfast --db yard.db --actor sam request triage 1
python -m standfast --db yard.db --actor sam request convert 1 \
  --scheduled-date 2026-12-28
python -m standfast --db yard.db --actor sam request complete 1 \
  --completed-on 2026-12-28 --outcome-notes "Guardrail replaced"
```

## Ageing and SLA reports

The ageing report lists open requests by SLA due date with age,
ageing bucket (0–2, 3–7, 8–14, 15–30, 31+ days) and breach state.
The SLA report gives, per kind, met/missed/breached counts and
attainment in exact basis points over decided requests.

```bash
python -m standfast --db yard.db --actor sam report request-ageing --as-of 2026-12-26
python -m standfast --db yard.db --actor sam report request-ageing-summary --as-of 2026-12-26
python -m standfast --db yard.db --actor sam report request-sla \
  --period-start 2026-12-01 --period-end 2026-12-31 --as-of 2026-12-31
```

Open requests at or past their SLA due date queue an operations
reminder (record only, never sent). Service requests are included
in data export, the metrics snapshot carries a requests section,
and the doctor checks SLA dates and conversion links.

# Customer portal packs

A portal pack is a scheduled bundle of customer information —
hires, invoices, inspections, requests, balance, contracts —
generated on a cadence and logged with a manifest hash. It is
**record only**: generation writes a document record and a log
entry, and sends nothing anywhere. Delivering the pack to the
customer is a human step outside Standfast, the same honesty
rule as notifications.

```sh
standfast portal add --customer-id 3 --name "Monthly pack" --sections hires,invoices,balance --cadence monthly --first-due-on 2027-01-01
standfast portal due --as-of 2027-01-01
standfast portal generate 1 --generated-on 2027-01-01
standfast portal show 1
```

## Definitions

Sections are a closed list (`hires`, `invoices`, `inspections`,
`requests`, `balance`, `contracts`); unknown, duplicate or
empty section lists are refused. Cadence is weekly, monthly or
quarterly, with month-end clamping (31 January monthly is due
28 February, then 28 March — the schedule is computed from the
due date, so late generation never drifts it). Pack names are
unique per customer. Packs can be paused, resumed and archived;
only active packs come due or generate.

## Generation

Generating a pack reads each section set-based for that
customer, builds the pack document (kind `portal_pack`), and
logs the generation: period, document reference, per-section
counts, who generated it and when, and a SHA-256 manifest hash
of the canonical section data — so a pack quoted later can be
verified against what was generated. The next due date advances
from the schedule, skipping past the generation date, so
generating late does not shift future packs.

A due-pack reminder queues once per pack per due date to the
company email. Portal packs and their generation log join the
JSON export; the doctor checks that every generation carries a
well-formed manifest hash and section counts.

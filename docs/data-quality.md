# Data-quality rules

Data-quality rules (migration 58) are opt-in checks over the
records the business already holds. Nothing is checked until
rules exist: create your own or install the standard catalogue
of nine rules (idempotent; existing codes are kept).

## Closed check kinds

Rules name a check from a closed catalogue -- there is no
arbitrary SQL. The twelve kinds cover missing customer email or
phone, missing site address, zero component replacement cost,
missing component weight, zero hire rate, missing crew rate,
missing supplier email, missing vehicle payload, stale draft
hires and quotes (these two require `--threshold-days`), and
hires without a site. Closed, retired and inactive records are
excluded where the field no longer matters. A threshold on a
non-stale kind is refused rather than ignored.

Each rule has a unique lowercase slug code and a severity:
`info`, `warning`, `error` or `critical`.

## Runs and violations

`data-quality run --run-on DATE` evaluates every enabled rule in
one transaction and stores the run with its violations: entity
kind, id and reference, the severity snapshot, a plain-language
detail and the observed value (for stale drafts, the age in
days). Counts per severity are stored on the run. The command
exits 1 when the run found error or critical violations, 0
otherwise, so it can gate a script.

## Trend and persistence

`data-quality summary` shows rule counts, the latest run and
violations by rule. `data-quality trend` lists stored runs with
the change in violation count against the previous run (`null`
for the first). `data-quality persistent` names entities flagged
in every one of the last N runs -- and says plainly when there
are not enough runs to judge. `notify data-quality-reminders`
queues one reminder for the latest run when it found serious
violations. Doctor verifies stored run counts against the
violations they summarise.

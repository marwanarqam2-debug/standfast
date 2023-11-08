# KPI snapshots and the report builder

Live metrics forget yesterday. Two tools fix that: KPI snapshots
freeze the headline numbers per day, and saved report definitions
make the same operational question answerable the same way every
week.

## KPI snapshots

```bash
standfast kpi definitions
standfast kpi capture
standfast kpi capture-all --as-of 2026-02-01
standfast kpi show
standfast kpi trend --key utilisation_bp --key outstanding_cents
standfast report kpi-trend
```

`kpi capture` (alias `capture-all`: every registered KPI in one
snapshot) freezes exact integer values extracted from the live
metrics snapshot. Ratio KPIs are basis points computed exactly,
half-up, from a stored numerator and denominator — utilisation is
committed units over serviceable stock, collection is collected
over invoiced — and the value is `null` when the denominator is
zero. A yard with no serviceable stock has no utilisation, not
0%.

Capture is idempotent per day: capturing again returns the stored
snapshot untouched. `--replace` is the explicit way to re-freeze a
day, and the replacement is recorded. `kpi trend` reports each
KPI's series with first, last, delta and delta in basis points of
the first value (`null` when the first value is zero or missing).

## Thresholds and alerts

```bash
standfast kpi threshold-set utilisation_bp --min 4000
standfast kpi threshold-set overdue_balance_cents --max 500000
standfast kpi alerts
standfast report kpi-alerts
```

A threshold is a floor, a ceiling, or both, in the KPI's own unit
(basis points for ratios, cents for money). Alerts compare a
snapshot (latest by default) against every threshold and exit `1`
on any breach, so a scheduled job can page on it. A KPI with no
value (zero denominator) against a set threshold is itself an
alert: the guardrail cannot be checked, which is exactly when a
human should look. Changing a threshold never rewrites a
snapshot.

## Saved report definitions

```bash
standfast report-builder catalogue
standfast report-builder create --name "open hires" --spec-json '{"entity": "hires", "columns": ["reference", "status", "start_date"], "filters": [{"column": "status", "op": "in", "value": ["reserved", "on_hire"]}], "sort_by": "start_date"}'
standfast report-builder run 1 --format csv --output open-hires.csv
standfast report-builder update 1 --spec-file spec.json
standfast report-builder history 1
standfast report-builder archive 1
```

A definition names an entity and columns from the closed export
registry allowlist (`report-builder catalogue` lists them), typed
filters (`eq`, `ne`, `lt`, `le`, `gt`, `ge`, `contains`, `in`,
`is_null`, `not_null`), optional `group_by` with
`aggregate_columns` (count plus exact sums), sorting and a row
limit of 1–10000. It is data, never SQL: no definition can name a
table or column outside the registry, filter values are always
bound parameters, and `contains` escapes LIKE wildcards so
searching for `50%` finds the literal text.

Runs render text, CSV (formula-guarded, so a customer named
`=Formula Co` cannot execute in a spreadsheet) or JSON, report
truncation when the row limit cuts the result, and are audited
with the definition version and row count. `--output` writes
atomically with `0600` permissions and refuses to overwrite
unless `--overwrite` is explicit.

Every edit is a new version; `history` keeps every previous spec,
so "the Monday report changed" is answerable. Archiving retires a
definition (it refuses to run) without deleting its history.

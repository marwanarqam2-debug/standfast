# Data: export, import, backup, restore and stocktake

Standfast's data lives in one SQLite file. This guide covers the four
ways data moves or is reconciled: export for reading elsewhere,
import for bringing reference data in, backup/restore for moving or
protecting the whole database, and stocktake for reconciling the
shelves with the system.

Exports and backups contain customer contact details, pricing and the
full trading history. Treat every export and backup file as
sensitive: they are written `0600`, exports and backups require an
actor and are audited, and they should be stored and transmitted
with the same care as the database itself (see
[SECURITY.md](../SECURITY.md)).

## Export

```bash
standfast --db yard.db --actor sam export json --output export.json
standfast --db yard.db --actor sam export csv customers --output customers.csv
standfast --db yard.db --actor sam export csv hire_lines   # to stdout
```

The JSON export is one envelope:

```json
{
  "format": "standfast-export",
  "format_version": 1,
  "schema_version": 9,
  "exported_at": "2026-12-24T09:00:00+00:00",
  "counts": {"customers": 12, "hire_lines": 340, "...": 0},
  "entities": {"customers": ["..."], "hires": [{"...": "...", "lines": ["..."]}]}
}
```

Entities are customers, sites, components, hires (with lines),
invoices (with lines), quotes (with lines), crews (with members),
vehicles and suppliers. `counts` covers child entities too
(`hire_lines`, `invoice_lines`, `quote_lines`, `crew_members`), so a
consumer can verify the payload is complete. Rows are ordered by id,
columns are in a fixed order, and nothing is paginated or truncated.

CSV export is one entity per file, including the child entities, with
the same stable column order. Standard CSV quoting applies, `NULL`
becomes an empty cell, and a text cell a spreadsheet would read as a
formula — leading `=`, `+`, `-` or `@`, even after whitespace — is
guarded with a leading apostrophe (`'=Acme`). Numbers are never
guarded. Standfast's importer removes exactly this guard, so an
exported CSV re-imports to the original values.

Writing to `--output` is atomic (temporary file, then rename),
`0600`, and refuses to replace an existing file without
`--overwrite`. Without `--output` the export itself is printed, for
piping; the JSON form then is the envelope, the CSV form a JSON or
text record carrying the CSV in `content`.

## Import

Import is deliberately narrow: **customers, components and suppliers**
— the reference data a yard brings from a spreadsheet or another
system. Hires, invoices and quotes are interlocking history and are
never imported; use a backup to move a whole database.

```bash
standfast --db yard.db --actor sam import customers customers.csv --dry-run
standfast --db yard.db --actor sam import customers customers.csv
standfast --db yard.db --actor sam import components components.json --on-duplicate update
```

Formats: CSV with a header row, or JSON as an array of records, an
object with the entity key, or a Standfast export envelope (the
entity is taken from it). `--format csv|json` overrides suffix
inference. Field names are the export column names; money fields are
integer cents (`credit_limit_cents: 50000` is 500.00 — no decimal
guessing). The export metadata fields `id` and `created_at` are
recognised and ignored: the target assigns its own ids and stamps.
Every other unknown field is refused — a misspelled column must fail
loudly, not silently drop data.

Semantics:

- **Dry run first.** `--dry-run` executes the identical code in a
  transaction that is rolled back, so the report — created, updated,
  skipped, failed, with row-numbered typed errors — is exactly what
  a real run would do, domain rules included. Nothing is written,
  not even an audit row.
- **Partial success is reported, not hidden.** The file runs in one
  transaction with a savepoint per row: a failing row rolls back
  only itself, the rest apply, and the report names every failure by
  row (CSV physical line, header is row 1; JSON array position).
  Exit code is 1 when any row failed, 0 when every row applied or
  was skipped. A crash or unexpected error rolls back the whole
  file.
- **Duplicates are explicit.** Identity is the customer/supplier
  name (case-insensitive) or the component SKU. `--on-duplicate
  refuse` (the default) fails such rows, `skip` leaves the existing
  record alone, `update` applies the fields present in the row
  (absent fields keep their values; an empty CSV cell clears an
  optional text field and leaves an integer field unset). A repeated
  identity inside one file follows the same mode. Two existing
  customers with the same name make the identity ambiguous and the
  row fails rather than guessing.
- Rows go through the domain services, so validation, status guards
  and audit apply exactly as if typed at the CLI. A component's
  stock pools (`stock_total`, `stock_damaged`, `stock_lost`) are set
  together under a final-state check (owned never below damaged +
  lost + committed) and audited as an import correction.
- Bounds: at most 100,000 rows and 50 MB per file.

Round-trip guarantee: exporting customers, components and suppliers
and importing them into a fresh database reproduces them identically
except `created_at`, which the target stamps itself.

## Backup

```bash
standfast --db yard.db --actor sam backup create --output-dir /backups
standfast backup verify /backups/standfast-backup-20261224T090000Z.db
```

`backup create` uses SQLite's online backup API — a consistent copy
even while the database is in use — into a timestamped `0600` file
(a second backup in the same second gets a numeric suffix, never
replaces the first), plus a manifest beside it
(`<name>.db.manifest.json`, also `0600`) recording the format and
Standfast versions, creation time, schema version, the row count of
every table, the file size and its SHA-256. The backup is audited in
the source database, so the audit row recording a backup is never
inside that same backup.

`backup verify` re-opens a backup read-only and reports integrity,
foreign-key violations, schema version against the supported one,
and — when a manifest is present — whether hash, size, schema
version and row counts still match it. A backup that fails is a
report with `status: "error"` and exit code 1, not an exception, so
a scheduled verification job can alert on it. An older schema is a
warning: restore it, then run `init` to migrate. A newer schema is a
failure: upgrade Standfast first.

## Restore

```bash
standfast --db yard.db --actor sam backup restore /backups/<name>.db --to restored.db
```

Restore verifies the backup first and refuses one that fails. The
target must be a **new path** by default. The copy is staged in a
temporary sibling, verified there against the backup's row counts,
renamed into place at `0600`, verified again, and stamped with an
audit row recording who restored what.

Overwriting an existing database is a deliberate two-step act:

```bash
standfast backup restore-token /backups/<name>.db --to yard.db
standfast --db yard.db --actor sam backup restore /backups/<name>.db \
    --to yard.db --overwrite --confirm-token <token>
```

The confirmation token binds one backup (by its SHA-256) to one
target path, so it cannot be reused for a different backup or
database. It is a confirmation device, not authentication — anyone
who can read the backup can compute it, just as anyone who can read
the database file already owns the data. Its job is to make
overwriting a live database something no script does by accident.
The overwritten file is first preserved beside the target as
`<name>.pre-restore-<timestamp>.db` (`0600`, with its manifest if it
had one). A target with a live write-ahead log is refused outright:
something may still have it open.

## Stocktake

```bash
standfast --db yard.db --actor sam stocktake create --yard-id 1 --blind
standfast stocktake sheet 1
standfast --db yard.db --actor jo stocktake count 1 --sku TUBE-48 --location-id 1 --quantity 58
standfast --db yard.db --actor sam stocktake submit 1
standfast stocktake recounts 1
standfast --db yard.db --actor pat stocktake recount 1 3 --quantity 57
standfast --db yard.db --actor sam stocktake submit 1
standfast stocktake variance 1
standfast --db yard.db --actor manager stocktake approve 1
```

A stocktake snapshots the located quantities in its scope — one
location (`--location-id`), one whole yard (`--yard-id`), or every
active yard (neither) — as the expected quantity per location,
component and condition pool, with the replacement cost at snapshot
time. While a stocktake is open, counting or in review, no second
stocktake may cover any of the same locations.

Counters (the `--actor` on each count) record what they find,
including stock the snapshot does not expect, which becomes a line
with expected zero. With `--blind`, the count sheet and count
responses hide expected quantities and variances until review, so
counters count the shelf rather than the paperwork.

Submission requires every line counted — an uncounted line is not a
zero. A variance at or beyond `--recount-threshold-units` (default
10; 0 means any variance), or worth at least
`--recount-threshold-value` at replacement cost when given, is
flagged for a recount by a **second counter**; the stocktake stays
in counting until flagged lines are recounted and it is submitted
again. The recount quantity becomes the line's final quantity; the
original count stays visible. A recount that still shows a large
variance is accepted — two counters agreeing the shelf differs from
the system is the point.

`stocktake variance` values every line at its snapshotted
replacement cost, with shrinkage, surplus and net totals overall and
per condition pool. Approval applies the counted quantities
atomically — location quantities set to the final counts, owned
stock moved by the serviceable variance, owned and damaged by the
damaged variance, one audit row per adjusted component — under
three guards re-checked inside the transaction:

- **Segregation:** the approver is none of the counters and not the
  submitter.
- **Freshness:** located quantities still match the snapshot. If
  stock moved during the count, approval refuses as stale rather
  than erasing the movement; cancel and recount.
- **Coherence:** owned stock never falls below damaged + lost +
  committed, and no location is filled past its capacity.

`stocktake cancel --reason TEXT` abandons a live stocktake without
changing any quantity, freeing its scope.

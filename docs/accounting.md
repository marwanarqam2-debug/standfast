# Accounting journal

Standfast keeps a double-entry journal derived from the operational
records it already holds. Nothing posts as a side effect of invoicing
or paying: derivation is an explicit, idempotent scan, so the journal
can be rebuilt and audited against its sources at any time.

## Chart of accounts

Account types are a closed list (`asset`, `liability`, `equity`,
`revenue`, `expense`) with a normal balance (`debit` or `credit`).
The standard chart installs twelve accounts; the ones derivation
posts to carry a `system_key`, so a yard may rename or renumber them
without breaking derivation. System accounts cannot be archived.

```bash
python -m standfast --db yard.db --actor sam journal accounts-install
python -m standfast --db yard.db journal accounts-list
python -m standfast --db yard.db --actor sam journal accounts-add \
  --code 6100 --name "Fuel" --account-type expense --normal-balance debit
```

## Derivation

`journal derive` scans invoices (issued and voided), payments,
credit notes, hire-purchase agreements/payments/settlements,
depreciation runs and paid pay runs. Each candidate carries a unique
source key, so re-running derivation never double-posts; it reports
what it posted, what was already posted, what was zero-value, and
what is blocked by a locked period. Blocked entries are never
backdated into the next open month — unlock the period or leave them
visible in the unposted report.

Every entry balances exactly in integer cents through one posting
path shared with manual entries: known active accounts, one-sided
positive lines, debits equal credits, locked periods refused. Posted
entries are never edited or deleted; a correction is a new entry.
A voided invoice derives its original entry plus an exact reversal
dated the void date, so the pair nets to zero and both are visible.
Credit notes do not split tax, because the source record does not;
the memo says so rather than inventing a split. Hire-purchase
interest is recognised up front per the frozen schedule, stated in
the memo, and an early-settlement rebate closes the receivable at
exactly zero.

```bash
python -m standfast --db yard.db --actor sam journal derive
python -m standfast --db yard.db journal list --source-type invoice
python -m standfast --db yard.db report journal-unposted
```

## Manual entries and periods

Manual entries use `CODE:debit:CENTS` / `CODE:credit:CENTS` lines
and balance through the same posting path.

```bash
python -m standfast --db yard.db --actor sam journal manual \
  --entry-date 2026-01-31 --memo "Opening balances" \
  --line 1000:debit:50000 --line 4000:credit:50000
```

Periods are calendar months. Locking requires a reason; unlocking
requires a reason and a different actor than the locker. Both are
audited.

```bash
python -m standfast --db yard.db --actor sam journal period-lock \
  --period-month 2026-01 --reason "January closed"
python -m standfast --db yard.db journal periods
```

## Reports and export

The trial balance is signed by normal balance (never
absolute-valued) and states whether it balances. The account ledger
shows an opening balance and a running balance. The CSV export is
formula-guarded, written atomically `0600`, refuses overwrite
without `--overwrite`, and is audited.

```bash
python -m standfast --db yard.db report trial-balance --as-of 2026-01-31
python -m standfast --db yard.db report account-ledger --account-code 1100
python -m standfast --db yard.db report journal-summary
python -m standfast --db yard.db --actor sam journal export-csv --path journal.csv
```

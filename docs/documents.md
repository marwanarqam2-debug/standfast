# Documents and settings

Standfast generates customer-facing documents from the records:
hire contract summary, quote, invoice, delivery/collection/transfer
note, handover certificate (from an inspection), statement of
account, the handover pack and the customer data pack (active hires, inspections due,
open snags and invoices, framework contracts, current inductions
and crew certifications — see [sites.md](sites.md)). A document is derived every time it is rendered, so it can
never disagree with the system of record.

```sh
standfast document invoice 12                      # plain text
standfast document invoice 12 --format html        # one HTML file
standfast --json document invoice 12               # structured data
standfast document invoice 12 --format html --output invoice-12.html
standfast document handover --hire-id 7            # latest inspection
standfast document statement 3 --date 2026-03-31   # as of a date
standfast document customer-pack 3                 # everything current
standfast document handover-pack 7                 # pack manifest with hashes
standfast document handover-record 1              # signed certificate record
```

## Rendering

- **Text** is deterministic, line by line, for printing or emailing
  as-is. Money prints as decimal amounts, prefixed with the currency
  code when one is set.
- **HTML** is a single self-contained file with inline print CSS.
  Every interpolated value is escaped — customer names, notes and
  defect descriptions are data, never markup.
- **JSON** (the global `--json` flag) prints the document structure:
  kind, number, reference, company profile, party, meta, sections,
  totals in integer cents, notes.

## Numbering and saving

Previewing burns no number: the document shows the entity reference
(invoice/quote/hire/delivery reference). **Saving** with `--output`
allocates the next number for that document kind (`INV-000001`,
`QUO-…`, `HIRE-…`, `DEL-…`, `HOC-…`, `STMT-…`, `PACK-…`, `HPACK-…`) inside the audit
transaction, renders with that number, and writes the file
atomically with `0600` permissions, refusing to replace an existing
file unless `--overwrite` is explicit. A refused overwrite is
checked before allocation, so it burns no number. Saving is a
mutation: an actor is required and the save is audited with the
number, reference, path, format and content SHA-256. Numbers are
never reused.

## Handover pack

`document handover-pack HIRE_ID` is the manifest for the pack
handed over with a scaffold: the hire contract, the handover
certificate from the latest inspection, every non-superseded RAMS
for the hire and every non-cancelled delivery note, each listed
with the SHA-256 of its rendered text so the receiver can verify
the copies match the system of record. Anything absent — no
inspection yet, no RAMS, no deliveries — is listed under
"Missing from pack" rather than silently omitted, and the pack
states whether it is complete. Signature lines close the
manifest.

## Handover record

`document handover-record CERTIFICATE_ID` prints the signed
handover certificate as recorded: both signatories and roles,
the tag colour and inspection result snapshotted at issue, and
the expiry tied to the inspection cycle. An expired or revoked
certificate states that plainly; the document never presents a
withdrawn handover as live. See [handover.md](handover.md).

## Settings and the company profile

Migration 10 adds a `settings` table storing **overrides only**;
keys, types and defaults are defined in `standfast.settings`.

```sh
standfast settings list
standfast settings get company.name
standfast settings set company.name "Acme Scaffold Ltd"
standfast settings set company.tax_id "GB 123 4567 89"
standfast settings set defaults.tax_rate_basis_points 2000
standfast settings set defaults.transport_base_cents 62.50
```

Company keys (`company.name/address/tax_id/email/phone/
currency_code`, `documents.footer`) print on every document.
Default keys apply only when a command omits the value, and the
chosen value is **snapshotted** onto the record created:

- `defaults.tax_rate_basis_points` — new invoices, quotes and
  purchase orders when `--tax-rate-bp` is omitted.
- `defaults.payment_terms_days` — new customers and suppliers when
  `--payment-terms-days` is omitted. (Invoice terms still default
  from the customer.)
- `defaults.transport_base_cents`, `defaults.transport_per_km_cents`,
  `defaults.transport_waiting_block_cents` — new deliveries, per
  field, when the charge flags are omitted.

Changing a setting never reprices history. Setting a value is
audited with old and new values; unknown keys exit 1, invalid
values exit 2, and a corrupt stored value fails loudly on read
rather than silently changing a tax rate.

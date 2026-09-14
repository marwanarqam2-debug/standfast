# Notifications

Standfast records that a message is due; **it never sends one**.
There are no mail/SMS provider credentials in the database and no
network code in this subsystem. A notification is queued from a
template, rendered, delivered by a human or an external tool
reading the outbox, and marked sent-manually. That boundary is
deliberate and is stated in `SECURITY.md`.

## Templates

Templates carry a code, a channel (`email`, `sms`, `letter`), a
subject and a body with `{variable}` placeholders. Variable names
must be plain identifiers. Rendering refuses missing variables and
unused supplied variables alike — a typo'd variable name fails
loudly instead of sending a half-filled message. `--escape-html`
escapes variable values for HTML mail; customer names are data,
never markup.

`notify install-defaults` installs the standard templates
(`invoice_issued`, `invoice_overdue`, `inspection_due`,
`quote_expiring`, `delivery_scheduled`) idempotently; existing
templates are never overwritten. Retired templates cannot queue
new notifications.

## Outbox lifecycle

```
queued -> rendered -> sent        (mark-sent: delivered elsewhere)
queued/rendered -> cancelled      (reason required)
```

`notify list/show` reads the outbox, `notify render` fills subject
and body from the template and the queued variables, `notify
mark-sent` records who delivered it and when, `notify cancel`
records why it will not go.

## Generators

Generators scan for due work and queue under a unique dedupe key
per (entity, stage), so re-running — by hand or on a schedule —
never duplicates:

- `notify invoice-issued <invoice-id>` queues the issued-invoice
  message once.
- `notify dunning --as-of <date>` queues overdue reminders at 7,
  14 and 30 days past due for issued invoices with a positive
  balance. An invoice 20 days overdue queues the 7- and 14-day
  stages it missed; each stage is a distinct record.
- `notify due-reminders --as-of <date> --within-days 7` queues
  inspection-due (on-hire hires whose next due date is within the
  window, including never-inspected hires due from their start),
  quote-expiring (sent quotes expiring in the window) and
  delivery-scheduled (planned deliveries in the window) reminders.

- `notify weather-reminders --as-of <date>` queues one reminder
  per at-risk job in the next three days, deduped per job and
  date. `notify overcommit-reminders` queues firm/dates where
  issued work exceeds stated subcontractor capacity in the next
  fourteen days. `notify disposal-reminders` queues open
  disposal lots closing within three days. All three are
  internal, record-only reminders like the tag, capacity and
  dispute generators.

- `notify handover-reminders --as-of <date>` queues issued
  handover certificates expiring within seven days, or already
  expired, once per ISO week. `notify supplier-review-reminders`
  queues supplier reviews still open after thirty days on the
  same weekly dedupe. Both are internal and record-only.

## Contact preferences

Each customer has a preferred channel and an opt-out flag
(`notify preferences <customer-id> --channel sms --opt-out`).
Generators honour both: opted-out customers and customers with no
recorded recipient for their channel (email address, phone, or
postal address) are skipped and counted in the generator result
with the reason — never silently dropped.

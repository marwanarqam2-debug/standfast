# Security

## Model

Standfast is a local, single-user-at-a-time tool. The database file is the
system of record and is created with `0600` permissions. There is no
account system and no telemetry. Two features can talk to a network, both
only when an operator explicitly runs them: the local API server
(`api serve`, loopback by default, token-authenticated, no TLS -- see
docs/api.md) and webhook dispatch (`webhook dispatch`, HMAC-signed
posts to subscribed URLs -- see docs/webhooks.md). Nothing else leaves
the machine, and neither runs unless invoked.

## Actors and the audit trail

Every mutation requires a named actor (`--actor` or `$STANDFAST_ACTOR`)
and is recorded in the audit trail in the same transaction as the change.
This is **attribution, not authentication**: anyone who can run the CLI
against the database file can claim any actor name. Protect the file with
operating-system permissions, and treat actor names as a record of who
said they did something, not proof.

## Input handling

- All SQL values are bound parameters; identifiers never come from input.
- Money is parsed exactly with `Decimal`; fractional cents are refused.
- Invalid input fails with a typed error and exit code 2. Nothing is
  silently clamped, corrected or skipped.

## Exports, backups and imports

Exports and backups contain customer details, pricing and trading
history: they are as sensitive as the database file. Export and
backup creation require an actor, are audited, and write `0600`
files that are never silently replaced. CSV exports guard
spreadsheet formula injection (leading `=`, `+`, `-`, `@`) so a
customer name cannot become a formula when opened in a spreadsheet;
the importer removes exactly that guard. Import refuses unknown
fields, bounds file size and row count, and runs through the domain
services, so imported data gets the same validation and audit as
typed data.

Restoring over an existing database requires an explicit overwrite
flag plus a confirmation token bound to the backup's hash and the
target path, and preserves the overwritten file as a safety copy.
The token is a deliberate-confirmation device, not authentication:
anyone who can read the backup can compute it. Protect backup and
export files with operating-system permissions and encrypted storage
where they leave the machine.

## API and webhooks

The API token comes from the environment or a `0600` token file, is
compared in constant time, and is never logged; request bodies are
size-capped and access logs carry no headers or bodies. The actor
header is attribution under the token, like `--actor` on the CLI.
Binding beyond loopback needs an explicit flag and a TLS proxy in
front -- the server itself speaks plain HTTP.

Webhook subscriptions store a secret *reference* (an environment
variable name), never the secret; exports carry the reference only.
Dispatch reads the secret from the environment, signs each delivery
with HMAC-SHA256, and refuses to run at all if a due event's secret
is missing. Subscription URLs are validated at subscribe time
(http/https, no embedded credentials).

## Notifications

Standfast never sends messages and holds no mail/SMS provider
credentials. Notifications are outbox records rendered from
templates; delivery happens outside the system and is recorded with
`notify mark-sent`. Rendered bodies contain customer and invoice
details, so treat outbox exports like any other customer data.
Template rendering escapes variable values on request
(`--escape-html`); customer names are data, never markup.

## Reporting a problem

Open an issue on the project repository, or contact the maintainer named
in `pyproject.toml`. Please do not include real customer data or database
files in a report.

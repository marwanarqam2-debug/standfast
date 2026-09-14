# Local API

Standfast can serve a small JSON-RPC 2.0 API over HTTP for other
programs on the same machine -- a dashboard, a spreadsheet macro, a
yard display. It is deliberately local: the server binds
`127.0.0.1` by default, speaks plain HTTP with no TLS, and refuses a
non-loopback bind unless `--allow-non-loopback` is explicit. Put a
TLS-terminating reverse proxy in front of it if it ever has to leave
the machine; do not expose it directly.

```bash
export STANDFAST_API_TOKEN="$(openssl rand -hex 24)"
standfast --db yard.db api serve --port 8765
standfast api methods
```

The token comes from `$STANDFAST_API_TOKEN` or `--token-file FILE`
(the file must be `0600`); it needs at least 16 characters, is
compared in constant time, and is never logged. Every request also
needs an actor header, because mutations land in the audit trail
under that name -- attribution, exactly as with `--actor` on the
CLI, not proof of identity beyond possession of the token.

## Requests

Only `POST /rpc` with a JSON body is accepted. Bodies are capped
(`--max-body-bytes`, default 65536; larger requests get HTTP 413).
Batches are refused: one call per request, so each call is one
transaction with one outcome.

```bash
curl -s http://127.0.0.1:8765/rpc \
  -H "Authorization: Bearer $STANDFAST_API_TOKEN" \
  -H "X-Standfast-Actor: dashboard" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"availability.list","params":{}}'
```

Params are typed and closed: unknown fields are refused, booleans
are not integers, dates must be ISO `YYYY-MM-DD`. Nothing is
clamped, defaulted silently, or skipped -- the same rule as the
CLI.

## Methods

`standfast api methods` lists the registry with each method's
parameters and whether it mutates. The registry is closed; there
is no generic table access.

| Method | Mutates | Purpose |
|---|---|---|
| `health.get` | no | database/schema health |
| `metrics.get` | no | the full operational metrics snapshot |
| `availability.list` / `availability.get` | no | component availability (by SKU) |
| `hires.list` / `hires.get` | no | hires, one hire with lines |
| `hires.create` | yes | create a draft hire |
| `quotes.list` / `quotes.get` | no | quotes, one quote with lines |
| `quotes.create` | yes | create a draft quote |
| `invoices.list` / `invoices.get` | no | invoices with derived status |
| `webhooks.subscriptions` / `webhooks.events` | no | subscriptions and outbox events |
| `webhooks.delivery` | no | delivery health and dead letters |
| `training.sessions` | no | sessions with places left |
| `training.matrix` | no | member x required-card matrix |
| `webhooks.sync` | yes | queue events from new audit rows |
| `training.book` | yes | book a member onto a session |
| `requests.list` / `requests.get` | no | service requests with SLA state |
| `requests.create` / `requests.convert` | yes | record a request; convert to job/extension |
| `testing.due` / `testing.overdue` | no | component test due states |
| `fleet.defects` / `fleet.licences` | no | open defects; licence states and gaps |
| `simulation.list` / `simulation.get` / `simulation.runs` | no | what-if scenarios and stored runs |
| `simulation.run` | yes | run and store a labelled projection (`as_of` required) |
| `simulation.compare` | no | headline deltas between two stored runs |
| `audit.summary` / `audit.actors` / `audit.segregation` / `audit.dormant` | no | audit analytics over the mutation trail |
| `tag.list` / `tag.get` / `tag.report` | no | scaffold tags by colour |
| `tag.create` / `tag.reassess` | yes | hang a tag; re-derive its colour |
| `capacity.list` / `capacity.get` / `capacity.overflow` / `capacity.suggestions` | no | capacity plans and rebalancing |
| `capacity.create` / `capacity.apply` | yes | snapshot/project; draft transfers once |
| `dispute.list` / `dispute.get` / `dispute.ageing` | no | customer disputes |
| `dispute.open` / `dispute.resolve_credit` | yes | open; uphold with credit note |
| `weather.list` / `weather.get` / `weather.for_date` / `weather.risk` / `weather.postpone` | no | weather records, risk flags, postponement |
| `weather.record` | yes | record observation/forecast (supersedes) |
| `subcontractor.rates` / `subcontractor.rate_lookup` / `subcontractor.capacity` | no | framework rates and capacity calendar |
| `subcontractor.rate_add` / `subcontractor.capacity_set` | yes | add rate; state crews |
| `subcontractor.scorecard` / `subcontractor.preferred` | no | scorecard and preferred ranking |
| `disposal.list` / `disposal.get` / `disposal.report` | no | disposal lots and proceeds/gain |
| `disposal.create` / `disposal.open` / `disposal.bid` | yes | lot lifecycle and bids |
| `disposal.award` / `disposal.settle` | yes | segregated award; settlement |
| `quality_audit.*` | mixed | audits, findings, corrective actions, summary |
| `onboarding.*` | mixed | cases, checks, segregated approval, activation |
| `programme.create` / `phase_add` / `depend` | yes | programmes, phases, dependencies |
| `programme.list` / `get` / `critical_path` / `slippage` / `timeline` | no | plan, float and forecast reads |
| `waiver.product_create` / `attach` / `claim` | yes | waiver products, cover, claims |
| `waiver.list` / `get` / `income` / `exposure` | no | cover, income and exposure reads |
| `load_check.record` | yes | run and record a load check |
| `load_check.list` / `get` / `summary` | no | recorded checks and pass position |
| `handover.draft` / `handover.issue` / `handover.revoke` | yes | certificate lifecycle, gated on tag and inspection |
| `handover.list` / `handover.get` / `handover.live` / `handover.expiring` / `handover.summary` | no | derived state, live certificate, expiry and summary reads |
| `supplier.scorecard` / `supplier.ranking` | no | exact lead, quality and price scorecard; preferred ranking |
| `supplier_review.open` / `supplier_review.decide` / `supplier_review.cancel` | yes | segregated review cases snapshotting the derived score |
| `supplier_review.list` / `supplier_review.get` / `supplier_review.summary` / `supplier_review.ageing` | no | review cases, counts and age buckets |

Mutating methods go through the same domain services as the CLI,
so validation, credit checks, audit rows and webhook events behave
identically.

## Errors

Errors are JSON-RPC error objects. `error.data.code` is the stable
Standfast error code and `error.data.exit_code` the CLI exit code
the same failure would produce (1 negative answer, 2 unusable
input), so clients branch on codes, not messages.

| JSON-RPC code | Meaning | HTTP |
|---|---|---|
| -32700 | body is not JSON | 400 |
| -32600 | not a valid JSON-RPC request (incl. batches) | 400 |
| -32601 | unknown method | 404 |
| -32602 | invalid params | 400 |
| -32001 | missing/wrong token or actor | 401 |
| -32002 | domain refusal (see `error.data.code`) | 409, or 503 for database errors |

Access logs go to the structured logger with method, path and
status only -- never headers, tokens or bodies.

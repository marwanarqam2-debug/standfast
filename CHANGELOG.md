# Changelog

All notable changes to Standfast are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.39.0] - 2023-12-27

### Added

- Crew welfare and near misses (migration 72): fatigue checks
  over exact worked-time windows with settings thresholds and
  stated reasons, segregated actions and completion, and a
  near-miss log with segregated review, with reminders,
  export, doctor, metrics/KPI and API.
- Independent design checks (migration 72): checker never the
  designer, findings by severity and category, verdict derived
  from open findings, critical findings never accepted, a
  sign-off document, reminders, export, doctor, metrics/KPI
  and API.
- Yard slotting plans (migration 72): exact pick frequency
  from the audit trail, shortfall lines from other yards
  within stated location headroom in velocity order, and
  segregated apply creating draft transfers, with export,
  doctor, metrics/KPI and API.

### Changed

- The CLI registry is one ordered list of module names instead
  of an import block and a module tuple restating them; date
  argument kwargs are shared instead of a `_DATE` dict per
  command group; doctor's pending-reference check covers the
  reference allocator's whole allowlist. Duplication measured
  under the 0.19% ceiling.

## [0.38.0] - 2023-12-27

### Added

- Handover certificates (migration 71): draft and issue gated
  on the derived scaffold-tag colour and the latest inspection,
  named issuer/receiver signatory roles, expiry tied to the
  inspection cycle, revocation with reason, live/expiring
  reports, reminders, a handover-record document, export,
  doctor, metrics/KPI and API.
- Supplier performance (migration 71): exact lead-time,
  quality-reject and price-variance scorecard with missing
  legs renormalised out, preferred ranking, receipt rejects as
  quality evidence, and segregated review cases snapshotting
  the derived score, with reminders, export, doctor,
  metrics/KPI and API.

### Changed

- One hire lookup and one hire-line-by-SKU lookup replace
  duplicated copies below their consumers; quality and yard
  audit lifecycles run on the shared transition helper; the
  KPI registry is one spec table in its own module and doctor
  has one error-report shape. Duplication measured under the
  0.19% ceiling, ratcheted down from 0.20%.

## [0.37.0] - 2023-12-27

### Added

- Insurance renewal cases (migration 69): open a case against an
  expiring policy, record quotes exactly as offered (starting
  after expiry), compare exact deltas, and accept segregated
  from the opener creating the successor policy atomically;
  decline, lapse and cancel are recorded decisions, with an
  expiring-without-case warning list, ageing/summary reports,
  reminders, a renewal-case document, metrics/KPI and API.
- Customer health score (migration 70): exact-fraction
  components (payment, utilisation, disputes, tenure at stated
  weights) renormalised over present components, bands,
  watchlist, daily snapshots with trend, reminders, metrics/KPI
  and API. No payment history is `None`, never invented.

### Changed

- Reminder generators share one declaration shape:
  `queue_internal`, `queue_internal_sets` and `queue_customer`
  replace hand-built item lists across operations, audit,
  credit, commercial, extension, hire-purchase and dunning
  generators; quality generators split to their own module.
- One policy-terms validation rule and the shared `customer_row`
  lookup replace duplicated copies; duplication back under the
  0.19% ceiling, ratcheted down from 0.20%.

## [0.36.1] - 2023-12-27

### Fixed

- plan_steps trimmed back under the 500-line module cap.

## [0.36.0] - 2023-12-27

### Added

- Pricing experiments (migration 67): control and variant price
  lists, deterministic salted-hash customer assignment stated in
  docs/experiments.md, outcomes booked to the assigned arm with
  exact per-arm conversion and revenue, segregated conclusion,
  and explicit exactly-once apply of an adopted experiment.
  Assignment and rate preview reprice nobody.
- Dismantle planning (migration 68): strike plans for live hires
  with a recovery snapshot of outstanding components, sequenced
  weighted steps sharing the erection step core (including
  reverse-erection generation), recovery forecasts within issued,
  exact variance and shortfall on completion, crew and vehicle
  links.
- Both wired through CLI text/JSON and reports, export (168
  entities), metrics sections and KPIs (59), doctor coherence
  checks (94), reminder templates (51, record only), documents
  (38 kinds) and local API methods.

### Fixed

- Store rollback guard: a storage abort that already closed the
  transaction no longer masks the original error with a
  no-transaction rollback failure.

## [0.35.0] - 2023-12-27

### Added

- Hire extension requests (migration 66): a customer request is
  recorded with the current expected end, extra chargeable weeks,
  the exact charge at snapshotted hire-line rates and the
  re-resolved current rate with its variance in basis points
  stated for the decision, never substituted. Approval and
  rejection are segregated from recording, expired requests
  cannot be decided late, withdrawal is recorder-only, and
  applying re-runs stock (outstanding against the physical
  fleet) and credit (quoted to the requested end plus unpaid
  balances) rechecks, refuses a stale end, and moves the hire
  exactly once through the variation path. See
  docs/extensions.md.
- Extension requests wired through CLI text/JSON and reports
  (ageing, summary with approval rate in basis points), export
  (162 entities), a metrics section and KPI (57), a doctor
  coherence check (92), pending/expired reminder templates
  (49, record only), the extension-request document (36 kinds)
  and local API methods.

### Changed

- Rewrite round: CLI `bind` infers optional dates, datetimes
  and money from signatures; one lifecycle transition helper
  (guard, update, audit, re-read, closed identifier allowlists,
  in-transaction guard, preserved error types) now serves
  archives, retirements, activations, cancellations and status
  setters across the yard, deleting the repeated transaction
  blocks; the store's row and lifecycle helpers live in their
  own modules under the size cap; document meta/notes assembly
  is consolidated in the document core; API registration
  infers the positional record id as `id`; CLI row rendering
  shares its pair formatting.

## [0.34.0] - 2023-12-27

### Added

- Portal access grants (migration 63): customer contacts granted
  named pack sections for an inclusive date window, derived
  pending/active/expired/revoked state, overlap refusal per
  customer and contact, and an allowed/denied access log.
  Pack generation under a grant includes only permitted sections,
  names what was withheld, and logs denials as evidence even when
  generation refuses. Record only; nothing is served or sent.
  See docs/portal-access.md.
- Fleet telematics log (migration 64): vehicle position and
  odometer pings entered by hand or imported from tracker CSV,
  stored as exact scaled integers and checked for plausibility
  against both neighbours (odometer never backwards, implied
  speed at most 160 km/h, straight-line distance within a stated
  GPS tolerance). Journey reconstruction, idling report and
  staleness summary derive from stored pings only. See
  docs/telematics.md.
- Design library (migration 65): named templates frozen from
  finalised designs, instantiation with parameter overrides that
  recomputes a new draft and traces every use, archiving, and
  usage statistics naming never-used templates. See the design
  library section of docs/design.md.
- All three subsystems wired through CLI and reports, export
  (161 entities), metrics sections and KPIs (56), doctor
  coherence checks (91), reminder templates (47, record only),
  derived compliance obligations, documents (35 kinds: portal
  grant letter), and local API methods, including new datetime
  and object API parameter kinds.

### Changed

- One strict CSV table parser (`csv_table.py`) now serves every
  import file; intake CSV orders refuse duplicate headers and
  wider-than-header rows instead of guessing.
- One validity-window state rule in `dates.py` serves insurance
  policies and certifications; the portal section vocabulary
  lives in one module; one spec-JSON parser serves design save,
  revise and template instantiation.
- The notify reminder commands are generated from one table of
  name, help and runner instead of parallel command and handler
  entries.

## [0.33.0] - 2023-12-27

### Added

- Training competency matrix (migration 61): role-by-course
  required levels (awareness, practitioner, advanced) as opt-in
  configured data, append-only assessments with assessor and
  evidence, gap report (met, below level, expired, missing),
  expiry forecast flagging gap-creating expiries, and booking
  suggestions that land as draft training sessions with the cohort
  booked and skips named. Draft sessions (`training session-add
  --draft`, `session-publish`) plan without confirming the date.
  See docs/competency.md.
- Yard safety audits (migration 62): scheduled yard walks with a
  standard ten-item checklist, hazard-required fails, owned and
  dated corrective actions verified segregated from completer and
  auditor, frozen score in basis points (not-applicable excluded),
  score trend by yard and month, and open-action reporting. See
  docs/yard-audits.md.
- Both subsystems wired through CLI and reports, export (156
  entities), metrics sections and KPIs (53), doctor coherence
  checks (88), reminder templates (45, record only), derived
  compliance obligations, documents (34 kinds: competency
  statement, yard audit), and local API methods.

### Changed

- One basis-points rate rule in `money.py` (half-up, `null` over
  no base) now serves every report rate; local copies in
  analytics, intake, investigation, approval, quality-audit,
  checklist, margin and KPI code are deleted. Rates that floored
  or banker's-rounded now round half-up (for example 2/3 is
  6667bp, not 6666). Capacity utilisation and training fill keep
  flooring deliberately, stated at their call sites.
- One status-count/status-total query in the store with closed
  table and column allowlists replaces per-report GROUP BY copies
  and the metrics by-status query; an unnamed status surfaces
  instead of being dropped. Tagged-unit `by_status` is now
  zero-filled like every other summary.
- One age-bucket rule in `dates.py`; document kinds derive from
  the single kind-to-prefix registry.

## [0.32.0] - 2023-12-27

### Added

- Component lifecycle (migration 60): chronological acquired /
  commissioned / refurbished / retired events per component line
  with quantity coherence, expected-life recording, age profile,
  calendar and wear-adjusted remaining life with stated method,
  replacement-capital forecast in exact cents, replacement-due
  reminders, a lifecycle statement document, metrics/KPI, export
  and import, doctor coherence check, and API methods. Events are
  the planning record and never move stock pools. See
  docs/lifecycle.md.
- Contract profitability: per-contract revenue, shared per-hire
  cost stack, frozen accrued rebate and margin with allocation
  stated in every result (unaccrued rebate preview beside the
  margin, never inside it), worst-first list, cohorts by status /
  start year / customer, renewal recommendation inputs with
  reasons and thresholds, a margin statement document, CLI,
  reports, API methods, contract expiry/hire metrics and KPI, and
  a doctor check that contract-linked hires, quotes and invoices
  belong to the contract customer. See docs/profitability.md.

### Changed

- Deduplication: one parameterised availability-view definition
  for migrations 19/26/38 (hash-pinned byte-identical SQL),
  migration 34 derives its designs table from migration 16, one
  credit-limit check, one CSV renderer, one price-list insert,
  and a public `hire_row` replacing fetch-or-raise copies.
  Duplication fell from 0.268% to about 0.16% and the ceiling
  ratcheted from 0.27% to 0.20%.

## [0.31.0] - 2023-12-27

### Added

- Approval workflows (migration 57): ordered segregated chains
  over purchase orders, price discounts and credit limits, with
  amount snapshots, expiry, dated scoped delegation, exactly-once
  apply, and an opt-in purchase-order send gate
  (`approvals.po_threshold_cents`). Summary, queue and ageing
  reports, expiring reminders, an approval document, and API
  methods. See docs/approvals.md.
- Data-quality rules (migration 58): opt-in rules over a closed
  twelve-kind check catalogue with severities, a standard
  nine-rule catalogue, stored runs and violations, trend and
  persistent-violation reports, reminders, a run document, and
  API methods. Runs exit 1 on error/critical violations. See
  docs/data-quality.md.
- Crew rostering (migration 59): shift patterns, draft ->
  published -> archived periods with segregated publish,
  one assignment per member-day, atomic rotations, rest-rule
  validation from settings, roster-versus-jobs/leave conflicts,
  exact fairness distribution, a roster document, and API
  methods. See docs/roster.md.

### Changed

- API, notification-generator and export registries are grouped
  by domain (operations/commercial) instead of by round; export
  entity columns are unchanged, order now groups operations
  before commercial. Approval steps, data-quality violations and
  roster assignments nest under their parents in JSON export.
- Roster validation is a pure core shared by publish (inside its
  transaction) and the validation report; shift patterns and
  due-date notification generators moved to their own modules.

## [0.30.0] - 2023-12-27

### Added

- Incident investigations (migration 56): one live investigation
  per incident with an append-only evidence log, conclusion
  requiring evidence and a root cause from a closed category
  list, recommendations converted to corrective actions or
  rejected with a reason, and sign-off segregated from lead and
  concluder (enforced in service and schema) that writes the
  root cause onto the incident only when none is recorded.
  Summary, root-cause share and ageing reports, overdue
  reminders, an investigation report document, and API methods.
  See docs/investigations.md.
- Hire profitability: full cost stack per hire (labour,
  transport, cross-hire, subcontract, damage, waiver net of
  premiums, and a stated-method depreciation share for assets
  linked to hire components), margin in cents and basis points
  (`null` at zero revenue), margin distribution, loss-making
  hires worst first, and customer profitability roll-up. See
  docs/profitability.md.

### Changed

- The CLI parser is cached per environment defaults, so repeated
  in-process invocations (the exhaustive help test above all) no
  longer rebuild ~900 subparsers per command: all leaf helps
  together now take under a second instead of minutes.
- Pricing, stocktake, settings, backup/data, system, cross-hire,
  planner, forecasting, maintenance, analytics, design and
  document CLI registration moved onto declarative command
  specs; behaviour is unchanged.
- Notification template catalogue split into a data module;
  investigation recommendations split from the lifecycle
  module; shared optional date-range and overdue helpers.

## [0.29.0] - 2023-12-27

### Added

- Multi-site programmes (migration 53): programmes for one
  customer with phases across that customer's sites, phase
  dependencies with lag days (cycles refused), an exact
  critical-path calculation (earliest/latest starts, float,
  slack to target; empty programmes report `null`), hire and
  job links checked for customer/site coherence, and
  slippage and per-site timeline reports. See
  docs/programmes.md.
- Damage waivers (migration 54): waiver products priced in
  basis points of hire value with excess and per-claim and
  aggregate caps, cover attached to a hire with terms
  snapshotted, claims split exactly between excess, waiver
  offset and customer, cash-basis income and exposure
  reports, and journal derivation for premiums and offsets
  (standard accounts 14 -> 16; the migration also widens the
  journal system-key and source-type vocabularies). See
  docs/waivers.md.
- Design load checks (migration 55): leg load against ground
  bearing with exact spreader sizing, tie duty classes and a
  labelled wind-load estimate, recorded as snapshots with
  their assumptions and the estimating-aid disclaimer. Tie
  allowables are stated estimating assumptions, not taken
  from any standard. See docs/load-checks.md.
- Wiring: schema 52 -> 55, export entities 132 -> 139,
  doctor checks 73 -> 77, notification templates 35 -> 38,
  KPIs 41 -> 44, document kinds 23 -> 26, metrics sections
  and API methods for all three subsystems.

### Changed

- API method registry now infers parameters from service
  signatures (`bind_service`), notification reminder items
  are built declaratively (`reminder_items`), metrics integer
  fields derive from query aliases, and table-rebuild helpers
  are shared (`schema_rebuild`, migration 50 unchanged
  byte for byte). Registry output verified identical.

## [0.28.0] - 2023-12-26

### Added

- Internal quality audits (migration 51): audits scheduled
  against exactly one scope (yard, site, customer or process),
  findings with severity and optional incident/defect links,
  corrective actions with owner and due date, verification
  segregated from completion, critical findings that cannot be
  accepted, and closure segregated from the completer and
  refused over open findings. Trend and summary reports with
  basis-point rates (`null` at zero denominators) and repeat
  categories. See docs/quality-audits.md.
- Customer onboarding (migration 52): cases gathering a
  prospect's details while credit-check, insurance-certificate
  and site-survey checks are recorded (latest per kind counts,
  waivers cite evidence), approval and rejection segregated
  from the opener, and activation creating the customer and
  first site atomically in the case's transaction. See
  docs/onboarding.md.
- Wiring: export entities 127 -> 132, doctor checks 69 -> 73,
  notification templates 33 -> 35 with corrective-action and
  onboarding reminders, metrics sections, and API methods for
  both subsystems.

### Changed

- CLI rewrite completed: every remaining lambda handler table
  now binds by parameter name (`bind` gained transforms,
  db-derived parameters, year-start dates and db-less
  functions), and duplicated date-order/segregation guards and
  tax-rate/payment-terms defaults consolidated into shared
  helpers with messages and stable codes unchanged.

## [0.27.0] - 2023-12-26

### Added

- Weather planning (migration 48): hand-recorded observations and
  forecasts (no external feed) with supersession, configured
  wind/gust/rain limits (`weather.*` settings), derived job risk
  flags (unknown forecast is never assumed safe), postponement
  suggestions to the first clear forecast date with an apply
  path that rechecks conflicts, forecast coverage gaps, and a
  lost-time report beside recorded delay minutes. See
  docs/weather.md.
- Subcontractor depth (migration 49): framework rates with
  validity windows and overlap refusal, rate lookup and
  issue-from-rate pricing, stated crew capacity beside issued
  work with overcommitment named, work-order defects, and a
  documented 0-1000 scorecard (on-time, defects, invoice
  variance; missing legs are `null`, never faked) with preferred
  supplier ranking. See docs/subcontractors.md.
- Asset disposal auctions (migration 50): lots of fixed assets
  and components with reserve prices, recorded bids that must
  beat the highest, segregated award disposing assets and
  deducting stock atomically, exact proceeds allocation,
  settlement, unsold return and relist, and a journal link
  (proceeds, accumulated depreciation, cost, gain/loss) derived
  on settlement. See docs/disposal.md.
- Wiring: export entities 120 -> 127, doctor checks 65 -> 69,
  notification templates 30 -> 33 with weather/overcommit/
  disposal reminders, KPIs 38 -> 41, disposal-lot document,
  webhook events for weather/disposal, day-board sections, and
  API methods for all three subsystems.

## [0.26.0] - 2023-12-26

### Added

- Scaffold tags (migration 45): green/amber/red cards per hire
  structure whose colour is derived from the latest statutory
  inspection and open defects, never chosen; assessment history
  is append-only, recording an inspection or resolving a defect
  reassesses active tags in the same transaction, and an active
  red tag refuses erect/deliver/collect job starts
  (`scaffold_tag_red`) while inspect/repair/dismantle still run.
  Tag document, red-tag reminders, configured amber window
  (`tags.amber_due_within_days`). See docs/tags.md.
- Yard capacity planning (migration 46): stored plans snapshot
  every active location and project stock by a stated growth
  assumption with exact ceiling arithmetic; overflow and
  utilisation per line (uncapped locations report `null`
  utilisation), rebalancing suggestions into other yards'
  headroom, applying creates draft transfers exactly once, and
  plans compare line by line. See docs/capacity.md.
- Customer disputes (migration 47): exact contested amounts
  against invoices or hires with an append-only evidence log;
  dunning pauses while a dispute is open or under review and
  counts what it paused; resolution is segregated, credit and
  write-off issue a credit note for the disputed amount,
  rejection resumes dunning including missed stages. Ageing
  buckets, outcome summary with uphold rate, dispute document.
  See docs/disputes.md.
- Export entities for tags, capacity and disputes (120); doctor
  checks for tag history, capacity arithmetic and dispute
  resolution coherence (65); metrics sections and KPIs for red
  tags, draft overflow and open dispute cents (38); notification
  templates and reminders for red tags, capacity overflow and
  dispute ageing (30); API methods `tag.*`, `capacity.*` and
  `dispute.*`; dispute pairs in audit segregation reporting;
  tags and open disputes on `hire show`.

### Changed

- CLI handler tables consolidated onto `bind`: it now parses
  decimal money to integer cents and ISO datetimes as well as
  dates, and the core, ops, assets, deliveries, incidents,
  transfers, cross-hire, environment, quotes, contracts, credit,
  KPI, invoicing, notifications, maintenance, gate, forecasting
  and workshop handler lambdas and helpers were deleted in
  favour of declarations.

## [0.25.0] - 2023-12-26

### Added

- Stock optimisation (migration 42): stored safety-stock runs
  from exact demand statistics (mean and population variance as
  fractions, service-level z by documented interpolation,
  safety stock ceil(z x sigma x sqrt(lead weeks)), cycle stock,
  MOQ-rounded reorder quantities, capital in exact cents with
  the cost source stated per line); applying a run creates one
  draft purchase order per supplier exactly once and reports
  unplaced lines. See docs/optimisation.md.
- Inspection checklists (migration 43): ordered templates with
  severities (standard template installs idempotently), per-item
  pass/fail/na results with photo paths only, derived
  pass/advisory/fail results, completion recording the statutory
  inspection with one defect per failed item, and failure-trend
  reports by item, customer and site. See docs/checklists.md.
- Customer portal packs (migration 44): scheduled pack
  definitions over closed sections and cadences, generated pack
  documents with SHA-256 manifest hashes and a generation log,
  schedule-anchored next due dates. Record only, never sent.
  See docs/portal.md.
- Export entities for optimisation, checklists and portal packs
  (114); doctor checks for line arithmetic, checklist
  completion links and generation manifests (62); metrics
  sections for all three; notification templates and reminders
  for due portal packs and stale checklists (27); API methods
  `optimisation.*`, `checklist.*` and `portal.*`.

### Changed

- Notification generators consolidated: every generator now
  declares reminder items and shared internal/customer runners
  own recipient handling, dedupe tallying and the transaction,
  deleting the repeated prologues from the audit, credit, ops,
  expiry, hire-purchase, dunning and due generators.

## [0.24.0] - 2023-12-25

### Added

- What-if simulation (migration 41): named scenarios with price
  and demand changes in basis points, horizon/history windows and
  fleet-purchase lines; exact-rational projections of revenue,
  utilisation and stock-outs from the demand forecast, capped at
  fleet, labelled as projections with assumptions stated and
  stored for comparison; price sensitivity sweeps and scenario
  cloning; simulation summary document. Live data is never
  mutated by a run. See docs/simulation.md.
- Audit analytics: actor activity with share in basis points,
  mutation heatmap by entity and day, segregation findings (same
  actor on both sides of a segregated pair, with the reading
  stated per pair), dormant actors/customers/components with
  definitions stated, and a headline summary; audit reminders
  queue findings and dormant actors monthly. Simulation
  entities join the JSON export (106 entities).
- API methods `simulation.*` and `audit.*`; metrics simulation
  section and audit findings; KPIs for segregation findings,
  dormant actors and simulation runs (35); doctor checks for
  simulation runs, purchase targets and enforced segregation
  pairs (59 checks); notification templates for segregation
  findings and dormant actors (25).

### Changed

- Rewrite-heavy round: audit calls, fetch-or-fail lookups and
  lifecycle status guards consolidated onto shared helpers across
  the service layer, the API method registry split from dispatch,
  and the architecture module catalogue replaced with the layered
  description. Duplication ceiling ratcheted to 0.27%.

## [0.23.0] - 2023-12-25

### Added

- Component testing (migration 38): test regimes targeting a
  component or category (component-specific shadows category),
  closed test kinds, method and interval, sample size in basis
  points; batch test records moving failures into a quarantine
  pool atomically (retest passes release exactly), quarantine
  subtracted from availability, yard reconciliation and stocktake
  floors; derived due/overdue states (never tested is due
  immediately), quarantine and summary reports, batch test
  certificate document and due reminders. See docs/testing.md.
- Fleet depth (migration 39): vehicle inspections with derived
  pass/fail from defect severities, defects linked to maintenance
  schedules, open critical defects taking the vehicle out of
  service at job/delivery/planner scheduling, driver licence
  categories with a per-driver opt-in expiry/category gate, and a
  vehicle cost report combining fuel, maintenance and
  depreciation in exact cents. See docs/fleet.md.
- Customer service requests (migration 40): extend, off-hire,
  inspection, repair, collection and other kinds; priority-scaled
  SLA targets frozen at creation; new/triaged/scheduled/completed
  workflow with reasoned cancel/reject; conversion exactly once
  to a scheduled job or a hire extension variation; ageing
  buckets and SLA attainment reports and reminders. See
  docs/requests.md.
- Export entities for testing, fleet and requests (103 total),
  metrics sections and KPIs (32 total), seven doctor integrity
  checks (56 total), three notification templates (23 total),
  day-board sections, compliance obligations for licence expiry,
  webhook events and JSON-RPC methods for the new domains.

## [0.22.0] - 2023-12-25

### Added

- Accounting journal (migration 35): chart of accounts with closed
  types and system keys, balanced double-entry posting through one
  path, idempotent derivation from invoices, payments, credit
  notes, hire-purchase, depreciation and paid pay runs (unique
  source keys, never double-posted, locked-period candidates
  reported blocked rather than backdated), manual entries, month
  period locking with segregated unlock, trial balance signed by
  normal balance, account ledger, unposted report and
  formula-guarded CSV export. See docs/accounting.md.
- Payroll (migration 36): configured deduction rules (basis points
  of gross or flat cents, optional cap; labelled configured data,
  no tax-table claims), pay runs from approved timesheets with
  exact gross/deductions/net, segregated approval, payment marking
  timesheets paid atomically, cancellation freeing timesheets,
  payslip document, year-to-date/deduction/unpaid reports and due
  reminders. See docs/payroll.md.
- Erection planning (migration 37): plans linked to design, hire,
  site and crew; sequenced steps with basis-point weights summing
  to exactly 10000 before activation; sequence gating; hold points
  requiring inspection sign-off (failed or wrong-hire inspections
  refused, named sign-off segregated); delay reasons for late
  completion; progress/delay/hold-point reports and reminders.
  See docs/erection.md.
- Export entities for journal, payroll and erection (97 total),
  five doctor integrity checks (49 total), accounting/payroll/
  erection metrics sections, and payroll/erection notification
  templates (20 total).

### Changed

- CLI registry modules are data (`cli_args.cli_module` builds
  register/register_reports/dispatch, including standalone
  commands); list services share `store.filtered_rows` and
  `validate.choice_or_none` instead of repeating clause boilerplate;
  one CSV row renderer serves every export.

## [0.21.0] - 2023-12-25

### Added

- Two design kinds (eight total): temporary roof (span/pitch/
  sheeting take-off with a stated-assumption wind-uplift warning)
  and propping/shoring (grid tightened until the exact load per
  prop is within stated capacity, head/base plates, lacing and
  bracing). Both carry the estimating-aid disclaimer, save and
  revise like other kinds, and quote from saved designs with
  standard SKUs. See docs/design.md.
- Compliance calendar (migration 34): obligations with a closed
  kind list (insurance, certification, maintenance, inspection,
  policy review), owner, due date, recurrence and warning window;
  derived obligations synced idempotently from policy, certification,
  maintenance and inspection expiries; completion spawns the next
  occurrence from the due date; calendar/owner/kind/month reports,
  due reminders, doctor checks, export entity and metrics section.
  See docs/compliance.md.
- Handover pack document: manifest of the hire contract, latest
  handover certificate, RAMS and delivery notes with SHA-256
  hashes, missing items stated, per-kind numbering (HPACK-).
  See docs/documents.md.

### Changed

- CLI handler tables bind domain functions to arguments by
  parameter name (`cli_args.bind`) instead of hundreds of lambdas;
  customer/supplier contact updates share one validator; the
  chunked test gate defaults its basetemp onto disk.

## [0.20.0] - 2023-12-25

### Added

- Webhook outbox (migration 32): subscriptions with a closed event
  list and secret references (environment variable names, never
  secrets), events synced exactly once from the audit trail,
  explicit signed dispatch (HMAC-SHA256) with exponential backoff
  and dead-lettering, retry/cancel, delivery-health report, and
  dead-letter ops reminders. See docs/webhooks.md.
- Training planning (migration 33): courses, sessions and bookings
  with capacity, waitlist promotion and clash checks; atomic
  completion feeding training records and, only when explicit,
  certification grants; member-by-requirement training matrix,
  session-fill and expiry-forecast reports, attendance document,
  and session reminders.
- Local JSON-RPC API: closed method registry over the domain
  services (availability, hires, quotes, invoices, metrics,
  health, webhooks, training), bearer-token auth with a required
  actor header, typed params, body limits, loopback bind by
  default. See docs/api.md.
- Settings `training.warning_days` and
  `webhooks.default_max_attempts` (25 settings); notification
  templates for webhook dead letters and training sessions (17);
  export now covers 85 entities; metrics gained webhook/training
  sections; doctor now runs 42 checks; KPIs now 27.

### Changed

- Notification ops/expiry/due reminders, metrics sections, the KPI
  registry and the settings registry are spec tables: adding a
  reminder, section, KPI or setting is adding a row.

## [0.19.0] - 2023-12-25

### Added

- EDI-style order intake (migration 29): documented CSV/JSON order
  files with a per-order idempotency key, all-errors validation
  report, dry-run that persists nothing, duplicate detection (an
  invalid order does not claim its key, so a corrected resend can
  proceed), accept into a draft hire or quote in one transaction,
  reject with reason, batch accept with per-order results, and
  summary/pending-ageing reports. Import never creates work by
  itself. See docs/intake.md.
- KPI snapshots (migration 30): dated capture of 24 headline metrics
  with exact values and stated denominators (ratios are `null` at a
  zero denominator, never a fake zero), idempotent per day with an
  explicit audited `--replace`, threshold configuration, breach
  alerts (including a missing value against a set threshold) and a
  trend/delta report. See docs/reporting-depth.md.
- Report builder (migration 31): saved, versioned report definitions
  over a closed entity/column allowlist with typed bound-parameter
  filters, grouping and aggregates, run to text/CSV (formula-guarded)
  or JSON. No arbitrary SQL: stored definitions are re-validated
  against the allowlist at run time.
- Export now covers 79 entities (intake batches/orders/lines,
  KPI snapshots/values/thresholds, report definitions/history, with
  recursive nesting); metrics gained intake/KPI/report-builder
  sections; doctor now runs 38 checks.

### Changed

- Every remaining manual CLI registration (core, crew/vehicle/job/
  inspection, invoicing, purchasing, contracts, incidents,
  deliveries, quotes, assets, transfers) is now a declarative
  command spec; argument names, defaults, choices and help text are
  unchanged.
- One `require_row` fetch-or-raise helper in the store replaces the
  per-module copies; one site-belongs-to-customer check serves hire
  and quote creation; one `schedule_for_asset` unpacks stored assets
  for depreciation. Duplication ceiling ratcheted to 0.28%
  (measured 0.27%, zero duplicated bodies).

## [0.18.0] - 2023-12-25

### Added

- Hire-purchase / rent-to-own (migration 26): agreements with an
  exact amortisation schedule (final instalment absorbs rounding;
  principal sums to the financed amount to the cent), deposit and
  instalment payments allocated oldest-first, arrears ageing,
  default/reinstatement, early settlement with the unearned-interest
  rebate computed exactly, ownership transfer writing stock off on
  completion, repossession returning serviceable units to the pool
  and damaged units to the damaged pool, arrears/portfolio/exposure/
  dues reports, a statement document and monthly arrears reminders
  (15 templates). Active agreements commit stock in the availability
  view (`hp_committed`). See docs/hire-purchase.md.
- Waste and environment (migration 27): waste streams and
  consignments with carrier, destination, exact gram weights and
  hazardous-evidence rules (licence plus transfer note), voiding
  with reason, diversion-rate and monthly reports, and a carbon
  estimate from logged fuel with the factor stated and labelled an
  estimate. See docs/environment.md.
- Yard gate log (migration 28): vehicle/visitor entry and exit with
  purpose and linked delivery/job/site, double-entry refusal,
  on-site list, overstay report against a configurable threshold,
  and a non-blocking visitor-induction advisory.
- Settings `environment.diesel_co2_grams_per_litre` and
  `environment.gate_overstay_hours` (23 settings); export, metrics
  and doctor coverage for all three subsystems (doctor now 33
  checks).

### Changed

- One home for calendar arithmetic (`dates.py`); doctor checks are
  a declarative spec table; document sections share builders;
  internal notification reminders share one queue helper; ops
  reminders split out under the module cap; yard, budget, tender,
  workshop, insurance, pricing, permit, certification, labour,
  subcontractor and notification CLI registration is declarative
  command specs.

## [0.17.0] - 2023-12-25

### Added

- Kits/bundles (migration 23): named component recipes with a
  discount in basis points, availability as the scarcest ingredient,
  pick lists with explicit shortfalls, explosion onto hires/quotes
  through ordinary lines at resolved rates with the kit discount
  applied last and snapshotted, price preview, duplicate, usage and
  return-completeness reports. See docs/kits.md.
- Tagged units (migration 24): serial/barcode/RFID units as a named
  subset of pooled stock — registration refused beyond the pool,
  scan out/in/inspection/damage/lost/found/retire transitions moving
  pooled counters in the same transaction, atomic numbered range
  registration, missing/stale/label reports and pool reconciliation.
- Customer credit scoring (migration 25): documented 0-1000
  payment-behaviour score (timeliness, overdue frequency,
  utilisation, tenure, volume; exact arithmetic), bands, recommended
  limit, snapshots/trend, watchlist, apply-recommended, and a reserve
  advisory that only blocks when `credit.block_poor_score` is on.
  See docs/credit.md.
- Credit-watchlist and missing-tag notification generators (14
  default templates, record only); export, metrics and doctor cover
  kits, tagged units and credit snapshots.

### Changed

- CLI nested-list labels are derived from the key instead of a
  hand-kept table; contract price-list lookup is shared by hires and
  quotes; credit reminders split out of the notification generators.

## [0.16.0] - 2023-12-24

### Added

- Budgeting and job costing (migration 21): monthly budgets by
  revenue/cost category with exact-cent spreading, yard cost-centre
  allocations, actuals traced to operational records (unmeasured
  categories reported as such, never as zero), variance and rolling
  forecast reports, per-hire/job cost estimates against actual
  labour/transport/cross-hire/subcontract/damage elements, and a
  worst-first hire margin report. See docs/budgeting.md.
- Tender management (migration 22): bid opportunities with deadline,
  estimated value and win probability; weighted bid/no-bid checklist
  scoring with documented bid/marginal/no-bid thresholds and no
  verdict from an incomplete checklist; submit/decide/withdraw
  lifecycle with mandatory decision dates and loss reasons;
  probability-weighted pipeline, deadline and win/loss reports;
  one-time conversion to a draft quote; 14/7/1-day deadline
  reminders through the notification outbox (record only). See
  docs/tenders.md.
- Export and metrics cover budgets, budget lines/allocations, cost
  estimates, tenders and checklist items.

### Changed

- Test suite speed: shared session template database copied per test
  instead of re-running every migration, one shared CLI fixture, and
  migrations applied in a single transaction on initialise. A
  chunked gate (`tools/chunked_gate.py`) runs the suite in balanced
  test-file chunks with combined coverage; CI shards the test matrix
  four ways and enforces the coverage floor in a dedicated job.

## [0.15.0] - 2023-12-24

### Added

- Dispatch and route planning (migration 20): grid coordinates for
  sites and yards (straight-line estimates, labelled as such),
  multi-stop route sequencing by nearest-neighbour plus 2-opt,
  combined payload/volume load checks, delivery-window and
  daily-driving-cap gates on confirmation, diary conflict checks,
  exact bounded vehicle-assignment optimisation, dispatch board,
  driver-hours report, and a fuel/mileage log with full-tank
  consumption and cost-per-km. See docs/dispatch.md.
- Site operations (migration 20): site inductions with expiry and
  an opt-in scheduling gate, access permits/keys register, toolbox
  talks, site diary, weather delays with reschedule suggestions,
  and a snagging list per hire with segregated verification. See
  docs/sites.md.
- Customer data pack document: active hires, inspections due, open
  snags and invoices, framework contracts, current inductions and
  crew certifications. Record only; never sent.
- Induction renewal without a cover gap, applying a weather-delay
  reschedule suggestion through the normal diary checks, toolbox
  attendance report (absent members first), snag ageing buckets,
  and a monthly fuel cost report.
- Day-board sections for routes, overdue snags, expiring inductions
  and overdue access items; doctor checks for routed deliveries,
  snag sites, induction overlaps and fuel odometers; export
  entities and metrics sections for dispatch and sites.

### Changed

- The day board is table-driven, so its payload and counts are
  derived from one section list and cannot drift apart.
- Dispatch and site CLI registration is declarative command specs
  over one shared registrar, instead of per-command parser code.

## [0.14.0] - 2023-12-24

### Added

- Insurance policies and claims (migration 17): derived
  pending/active/expired state, renewal as a new period, claims
  linked to incidents/hires/jobs with loss-inside-cover enforcement,
  settlement capped by claim, limit and excess, cover-adequacy
  checks for hires and jobs, claims-ratio report, 90/30/7-day and
  lapsed expiry reminders, day-board and doctor warnings. See
  docs/insurance.md.
- Subcontractors (migration 18): firm register with
  insurance/certification expiry gates on new work, work orders at
  frozen agreed prices with segregated completion sign-off, their
  invoices matched three ways (agreed, signed off, invoiced) with
  recorded variance and segregated payment approval, spend and
  expiry reports. See docs/subcontractors.md.
- Cross-hire (migration 19): kit hired in from other firms joins
  availability through a distinct `cross_hired` column while owned
  pools and `owned_available` stay honest; returns capped at units
  not covering committed hires, written-off units payable at
  replacement cost, margin/overdue/exposure reports.
- Export entities and metrics sections for insurance,
  subcontractors and cross-hire.
- Work-order and cross-hire-note documents; cross-hire period
  extension (forward only, reasoned); day-board sections and ops
  reminders for overdue cross-hire and subcontractor insurance;
  doctor check for open work beyond a firm's insurance.

### Changed

- CLI dispatch is now handler tables over one shared lookup in
  every command module; the last if-chains (core, quotes,
  notifications, deliveries, invoicing, analytics, design,
  purchasing, contracts, labour, assets, planner, forecasting,
  transfers) are deleted. Expiry notification generators live in
  their own module.

## [0.13.0] - 2023-12-24

### Added

- Design depth: birdcage, stair/access tower, loading bay,
  cantilever (counterweight ballast from the overturning moment at
  a stated factor of safety) and chimney saddle take-offs alongside
  the facade scaffold, all sharing one geometry/assembly core and
  the estimating-aid disclaimer. Saved designs (migration 16) with
  revision/supersession, finalising, item-level comparison and
  design -> quote -> hire traceability; quotes can be drafted from
  a saved design of any kind. See docs/design.md.
- `doctor` deep consistency checks (stock pools, availability,
  totals reconciliation, references, audit actors, foreign keys,
  saved designs recompute) with exit 1 on problems, and audit
  filters by actor, action and date range.
- Quality gates: seeded property tests (money round-trip, billing
  monotonicity, tax split-invariance, design growth, ballast
  coverage), stock conservation fuzz, docs-example parsing,
  exhaustive CLI help coverage (which caught and fixed bare `%`
  in three help strings), and a duplication gate in CI with
  ratcheted ceilings (0.30% shingle share, zero duplicated
  function bodies).

### Changed

- CLI dispatch for permits, incidents, maintenance, workshop,
  certifications and yards is now handler tables over one shared
  lookup instead of nested if-chains.

## [0.12.0] - 2023-12-24

### Added

- Demand forecasting: weekly units-out history per component (zeros
  filled, current partial week excluded), exact rational arithmetic
  (moving-average level, least-squares trend, monthly seasonal
  index), point forecasts with a stated prediction interval,
  stock-out risk against fleet plus on-order, purchase
  recommendations integrating reorder point, lead time and supplier
  MOQ, holdout backtest (MAPE/bias/interval coverage), and a
  by-category catalogue summary. See docs/forecasting.md.
- Framework contracts (migration 14): draft/active/terminated with
  derived expiry, committed minimum spend/units, price-list rate
  card, rebate tiers, hire/quote/invoice linking with rate-card
  pricing, spend and commitment pace, rebate accrual frozen per
  period and credited as a credit note, rebate liability report,
  expiry report and 90/30/7-day reminders, renewal cloning,
  minimum-spend shortfall invoice after term, spend by month, and
  call-off orders (draft line amendment, fulfil into a draft hire).
  See docs/contracts.md.
- Fixed assets (migration 15): vehicles/equipment/component
  batches, straight-line and reducing-balance schedules with exact
  cent allocation (final month absorbs the remainder), idempotent
  monthly depreciation run plus catch-up range, net book value,
  disposal gain/loss and disposals report, register CSV export,
  depreciation by month/forecast, and capitalising received batches
  at purchase cost. See docs/assets.md.
- Framework contract summary document; contracts, call-offs,
  accruals, assets and depreciation entries in data export; contract
  and asset sections in metrics.

### Changed

- One reference allocator and one shared CLI NOT_HANDLED sentinel
  replace per-module copies; stock position (available/on-order/
  reorder/best supplier) has one home shared by reorder suggestions
  and forecasting; asset reporting split from the register module.

## [0.11.0] - 2023-12-24

### Added

- Labour (migration 13): crew member hourly rates and overtime
  multipliers, weekly timesheets (Monday start) with overtime
  auto-classification after 480 worked minutes a day, daily/weekly
  caps, rate snapshots, job-linked entries checked against the diary
  duration, segregated submit/approve/reject/pay lifecycle, labour
  cost reports by job/hire/customer/week/member, actual-vs-design
  crew-hours variance, and a formula-guarded payroll CSV export.
  See docs/labour.md.
- Leave records and partial-day availability exceptions, with
  segregated decisions and diary-clash reporting on approval.
  Approved leave and exceptions block job scheduling/rescheduling
  and delivery driving, naming the member; pending leave does not.
- Scheduling planner: earliest workable slot and crew suggestion
  replaying every diary check (overlaps, deliveries, certification,
  leave, maintenance) with per-day blockers and rejection reasons,
  plus day/week boards composing jobs, deliveries, inspections due,
  permits expiring, maintenance due and crew away.
- Yard-to-yard transfer orders with an in-transit pool: dispatch
  picks source shelves all-or-nothing, part-receipts shelve at the
  destination, variance writes off into the lost pool with a
  reason, and reconciliation subtracts in-transit stock. Transfer
  ageing, yard stock summary and multi-yard hire fulfilment plans.
- Labour depth: overtime/cap limits as typed settings, crew-week
  bulk timesheet opening, hire margin and leave balance reports,
  crew utilisation actual minutes, non-overlapping availability
  exceptions, fulfilment plans turned into draft transfers, board
  transfers-in-transit section, transfer note document, and ops
  reminders for stale timesheets and ageing transfers.
- Export gains timesheets (entries nested), leave, availability,
  yards, locations, component locations and transfer orders (lines
  nested); crew members export their rates. Metrics gain labour
  and transfer sections.

### Changed

- `hires.py` split at the returns seam into `hire_returns.py`
  (post-v0.10.0, keeping every source module at most 500 lines).
- Export registry split into `export_registry.py`; hire pick list
  and fulfilment share one greedy shelf allocator; CLI ops dispatch
  is a handler table; workforce live-work guard and diary filters
  each have one home.

## [0.10.0] - 2023-12-24

### Added

- Pricing rules (migration 11): named price lists (draft/active/
  archived, validity windows, cloning, per-component items), customer
  pricing tier/discount/assigned list, duration discounts by
  whole-week threshold, and a documented rate resolution order —
  explicit rate, then customer price list, then standard catalogue
  rate, then customer and duration discounts each rounded half up.
  Hire and quote lines snapshot the resolved rate; every rate change
  is recorded in price history. Bulk rate adjustment by signed basis
  points with dry-run preview, margin/payback report, customer tier
  report, and a rate preview that writes nothing. See
  docs/pricing.md.
- Hire extensions and variations: extend the expected end date with
  a credit re-check, vary line quantities on draft/reserved hires
  with stock and credit checks, remove reserved lines, and an early
  off-hire credit calculation (whole weeks saved at snapshotted
  rates, one-week minimum). All audited; adding a line at a
  different rate than the existing line is now refused.
- Notifications (migration 12): templates with `{variable}`
  placeholders (missing/unused variables refused, HTML escaping on
  request), an outbox lifecycle (queued/rendered/sent/cancelled),
  and idempotent generators — invoice issued, 7/14/30-day dunning,
  inspection-due, quote-expiring and delivery-scheduled reminders —
  honouring customer contact channel and opt-out, with skips counted
  by reason. Standfast never sends; delivery is recorded with
  `notify mark-sent`. See docs/notifications.md.
- Component volume (`volume_litres`, 0 = unrecorded): load planning
  and multi-trip splitting now check payload and volume together
  with exact excesses, loading refuses volume overload
  (`delivery_volume_exceeded`), and delivery notes carry volume
  totals.
- Export/import carry pricing tier, discount, contact preferences
  and component volume; export also includes price lists (items
  nested), duration discounts, templates and the outbox. Metrics
  gain pricing and notification sections.

### Changed

- Stock value report now returns unlocated serviceable/damaged
  values explicitly. A document save that fails at write time no
  longer burns its document number (allocation, write and audit are
  one transaction).
- Module splits at real seams: pricing resolution, notification
  templates, customer lookup (deleting the duplicated copy in
  receivables), and migrations 1-6 into `schema_early`.

## [0.9.0] - 2023-12-24

### Added

- Analytics package (`standfast.analytics`): revenue by month,
  customer (top-N with share) and component category, cash
  collection (invoiced vs collected vs outstanding by month), hire
  utilisation series (units out per day), fleet utilisation %,
  crew/vehicle utilisation, component profitability (hire revenue
  vs repair cost), quote conversion funnel by sent month, overdue
  trends at month ends, and stock value at replacement cost by
  pool/location. All set-based SQL with explicit date ranges, exact
  cent totals, empty months filled, ratios in integer basis points
  with stated denominators. See docs/reporting.md.
- Document generation (`standfast.documents`): hire contract
  summary, quote, invoice, delivery/collection/transfer note,
  handover certificate (inspection + hire + defects) and statement
  of account, rendered deterministically as text, self-contained
  HTML (every value escaped) or structured JSON. Saving allocates
  a per-kind document number, writes atomically `0600` refusing
  overwrite, and audits the save with its content hash.
- Settings (migration 10): typed registry storing overrides only —
  company profile printed on documents (name/address/tax id/contact/
  currency/footer) and operator defaults for tax rate, payment
  terms and transport tariff, applied only when a command omits the
  value and snapshotted onto the record created. `settings
  get/set/list` CLI; sets are audited. See docs/documents.md.

### Changed

- Reporting consolidated and rewritten: `reports.py`, `metrics.py`
  and the five `*_reports.py` modules are deleted, replaced by
  set-based implementations in `standfast.analytics` (customer
  exposure and invoice metrics are single aggregate queries;
  purchasing/workshop/yard/safety/maintenance reports compute
  ordering, ageing and verdicts in SQL). Public report behaviour
  and output shapes are unchanged.
- Duplicated helpers given single homes and their copies deleted:
  email validation (`validate.clean_email`), CLI optional-date
  parsing (`cli_args`), the atomic `0600` file writer (`files.py`,
  exports and documents share it), and component/stored-quantity
  lookups (`components.py`).
- CLI dispatch is a pure registry loop: init/health/core reports/
  audit moved from special cases in `cli.py` into `cli_system`;
  the delivery note's hand-rolled text renderer is deleted in
  favour of the shared document renderer.

## [0.8.0] - 2023-12-24

### Added

- Export: JSON envelope of the core entities (customers, sites,
  components, hires/invoices/quotes with lines, crews with members,
  vehicles, suppliers) with format/schema versions, exported-at and
  per-entity counts, plus CSV per entity in stable column order.
  Deterministic and exhaustive; spreadsheet formula injection is
  guarded on text cells; output files are atomic `0600` and never
  silently replaced; exports require an actor and are audited.
  `export list` shows the entities, columns and importable subset.
- Import of customers, components and suppliers from CSV or JSON
  (including an export envelope): unknown fields refused, money in
  integer cents, dry-run validation by executing the import in a
  rolled-back transaction, one transaction with a savepoint per row
  so row failures are reported partial by row number with exit 1
  while a crash rolls back the whole file, and explicit duplicate
  handling (`refuse`/`skip`/`update` by name or SKU). Rows go
  through the domain services; export→import into a fresh database
  round-trips identically except `created_at`.
- Backup and restore: timestamped online backups with a manifest
  (schema version, row counts, size, SHA-256), both `0600`;
  verification of integrity, foreign keys, schema version and
  manifest as a report with exit 1 on failure; `backup list` with
  hash status. Restore verifies before and after and lands on a new
  path by default; overwriting an existing database requires a
  confirmation token bound to the backup hash and target path and
  preserves a pre-restore safety copy. A live WAL target is refused.
- Stocktake: migration 9 adds stocktakes and count lines with
  expected-quantity snapshots per location/component/pool and
  snapshotted replacement costs. Scope is one location, one yard or
  every yard, with overlapping live stocktakes refused; blind counts
  hide expectations until review; found stock becomes an
  expected-zero line; large variances (units and/or value
  thresholds) require a recount by a second counter; the variance
  report values shrinkage and surplus at replacement cost; approval
  is segregated from counters and submitter, refuses a stale
  snapshot, and applies location and stock-pool adjustments
  atomically with per-component audit.
- Customer and component update commands, and component
  retire/reactivate with a live-commitment guard (retirement was
  previously unreachable).
- See docs/data.md for the full data guide; SECURITY.md now covers
  export/backup sensitivity and the restore token design.

### Changed

- Components split from `catalogue` into `components` (catalogue
  re-exports), and core CLI commands split from `cli` into
  `cli_core`, keeping every module under 500 lines. Reports that are
  a negative or partial answer (import, backup verify) carry their
  exit code in the payload.

## [0.7.0] - 2023-12-24

### Added

- Crew certification: card types with calendar-month validity (seeded
  standard catalogue plus yard-defined types) and requirements by job
  kind and role. Requirements are configured data — with none defined
  every crew is eligible, and `certification-requirement
  install-standard` installs the usual 22-row matrix (scaffolder and
  working-at-height for erect/dismantle/repair, inspector for
  inspect, driving licence for deliver/collect) idempotently. Cards
  are granted, renewed as linked successors and revoked with reasons;
  status is derived (valid, expiring within 30 days, expired,
  not-yet-valid, revoked) and expiry is the day before the validity
  anniversary with month-end clamping. Scheduling and rescheduling
  refuse an ineligible crew naming every gap; existing bookings are
  grandfathered. Training records carry refresher expiry and never
  grant a card by themselves.
- Permits to work against a hire, site and/or job, pending →
  approved with cancel/revoke reasons and derived expiry. A job
  flagged `--permit-required` cannot start without an approved
  permit covering its date referencing the job or its hire.
- Risk assessments (RAMS): hazard rows scored likelihood × severity
  on a 5×5 matrix before and after controls (low/medium/high/extreme
  bands, residual never above initial), draft editing, segregated
  approval (approver ≠ assessor, enforced in schema too), extreme
  residual risk unapprovable, supersession on successor approval,
  and reviews. A `--rams-required` job cannot start without an
  approved assessment in date.
- Incidents from near miss to fatal with coherent severity rules
  (a near miss injures nobody), lost-time tracking, corrective
  actions with owners and derived overdue, and closure requiring a
  root cause and no open actions. The incident-rate report counts
  by severity and month and rates per 100,000 crew-hours with the
  denominator stated — null when no completed jobs provide one.
- Migration 8 adds certification types/requirements, crew
  certifications, training records, permits, risk assessments and
  hazards, incidents and corrective actions, plus job
  permit/RAMS-required flags defaulting off, preserving existing
  data. See docs/safety.md.

### Changed

- Diary availability/overlap checks extracted to `job_checks`, and
  the CLI command-group table to `cli_registry`, keeping modules
  readable as command groups grow.

## [0.6.0] - 2023-12-24

### Added

- Workshop repair orders: damaged units are claimed from the damaged
  pool (optionally taken off a quarantine shelf) with checked source
  provenance (hire, inspection or stock), priority, and a lifecycle
  queued → in progress → completed/scrapped, with awaiting-parts and
  cancellation. Open orders allocate against the pool, so the same
  board cannot be promised twice and direct repair cannot bypass a
  claim. Parts consume serviceable stock only (shelved units come
  off their locations), labour is minutes at an hourly rate rounded
  half up, and stored costs reconcile in integer cents. Completing
  returns units to serviceable stock atomically, shelving them at a
  destination location with capacity and reconciliation checked;
  scrapping writes owned and damaged stock off together with a
  reason. Reports: repair queue by priority and age, turnaround by
  outcome and component, and repair cost versus replacement cost
  with economic/marginal/exceeds verdicts.
- Purchasing: suppliers with contact details, payment terms and
  per-component price lists (unit price, lead days, minimum order
  quantity); deactivation is refused with open orders. Purchase
  orders snapshot supplier prices, enforce minimum order quantities,
  charge tax half up on the subtotal in basis points, send with an
  expected date from the longest lead time, and cancel outright or
  by outstanding remainder. Goods receipts fulfil orders in part or
  in full, refuse over-receipt exactly, increase owned stock in the
  same transaction, and can put received units away serviceable
  atomically. Per-component reorder points drive reorder
  suggestions (available plus on-order against the point, cheapest
  supplier, minimum-order rounding), with supplier spend/lead-time
  and purchase-order ageing reports.
- Maintenance: service schedules for vehicles and named equipment by
  days and/or kilometres, service records that reset next due from
  the actual date and odometer reading (readings never go
  backwards), and a due/overdue report. A vehicle past a
  safety-critical service due date, or at its kilometre limit,
  cannot be planned for a job or delivery; the check runs inside
  the planning transaction. Vehicles record an odometer reading.
- Migration 7 adds suppliers, supplier price lists, purchase orders
  and lines, goods receipts and lines, repair orders and parts,
  maintenance schedules and service records, plus component reorder
  points and vehicle odometers, preserving existing data.

### Changed

- Coverage floor raised from 95 to 96.

## [0.5.0] - 2023-12-24

### Added

- Yards and locations: depots with bay, rack and quarantine locations,
  each with a code unique within its yard and an optional capacity in
  units. Component quantities per location and condition pool
  (serviceable/damaged) move by put-away, pick and move under quantity
  conservation: located stock may lag the pools (unlocated) but never
  exceed what the reconciliation rule expects in yards — serviceable
  is owned minus damaged, lost and on-hire outstanding; damaged is
  the damaged pool; lost units are never located. Capacity is exact
  (full is allowed, one over refused with the excess), blocked
  locations can be emptied but not filled, and `report
  reconciliation`, `report stock-by-location` and `report pick-list`
  surface drift, shelf contents and deterministic pick allocations
  with shortfalls.
- Transport: deliveries, collections and inter-yard transfers planned
  against hires (lines default from the hire, collections from
  outstanding quantities) or between yards, optionally attached to a
  diary job and inheriting its window. Vehicles record payload (kg)
  and volume (litres); load planning reports exact excess over
  payload and suggests multi-trip splits, and loading refuses
  overload and unrecorded payload. Vehicle and driver cannot be
  double-booked across deliveries or the job diary. Lifecycle
  planned → loaded → in transit → delivered, with unload, fail and
  cancel; completion records proof of delivery, per-line condition
  notes and actual waiting time, and a collection can record the
  hire return (including damaged quantities) in the same
  transaction. `delivery note` prints the driver's note as text or
  JSON.
- Transport charges in integer cents: base per trip including 30
  minutes of waiting, per-kilometre on whole-metre distance rounded
  half up, and waiting beyond the included half hour per started
  15-minute block. Rates are snapshotted at planning; the stored
  charge always reconciles with its breakdown.
- Migration 6 adds yards, yard locations, component locations,
  deliveries and delivery lines, and vehicle payload/volume
  (payload backfilled from the existing capacity), preserving
  existing data.

### Changed

- Split the quote and design modules at their seams
  (`quote_lifecycle`, `quote_conversion`, `takeoff`, `migrations`)
  so no source file exceeds 500 lines. No behaviour change.

## [0.4.0] - 2023-12-24

### Added

- Scaffold design take-off (`design takeoff`): component quantities
  for an independent tied scaffold from facade length, height, bay
  length, lift height, width, boarded lifts, load class
  (light/medium/heavy at 75/200/300 kg/m²) and tie pattern --
  standards, ledgers, transoms, boards, toe boards, guardrails,
  couplers by type, base plates, sole boards, ties and diagonal
  bracing -- plus estimated total weight, imposed load per boarded
  lift and erection/dismantle crew-hours. Formulas and assumptions
  are documented in `docs/design.md`; every result states it is an
  estimating aid, not structural certification. Invalid dimensions
  fail loudly; nothing is clamped.
- Quotes: draft quotes priced by component lines (catalogue rates
  snapshotted) and transport/erection/dismantle/manual lines, sent,
  accepted, rejected or expired under an enforced validity date, and
  converted to a draft hire atomically and once only. Tax rounds half
  up on the subtotal; the deposit is held on top of the total.
  `quote from-design` drafts a quote from a design take-off through a
  configurable item-to-SKU mapping (missing or retired SKUs are all
  named, nothing part-priced is created) and stores the take-off on
  the quote. `quote report` gives acceptance and conversion rates.
- `metrics` command: operational snapshot derived from the live
  records -- hires by status, units out and committed, stock
  utilisation, overdue inspections and invoices, revenue invoiced,
  collected, credited and outstanding, quote funnel, job diary and
  audit volume -- in text and JSON.
- Migration 5 adds quotes and quote lines, preserving existing data.

## [0.3.0] - 2023-12-24

### Added

- Invoicing: draft invoices raised manually or from a hire (hire weeks
  to the actual or expected end, damage and loss at replacement cost,
  deposit applied after tax), issued with a due date from the
  customer's payment terms, and voided only before money moves.
  Stored lifecycle is draft/issued/void; part_paid, paid and overdue
  are derived from totals, payments, credit notes and the due date.
- Tax at a configurable rate in basis points, charged once on the
  subtotal and rounded half up to the cent, so splitting a line never
  changes the tax. A deposit larger than the charges shows as a
  negative total: a refund due, uncapped.
- Payments (partial or full; overpayment refused, never held as
  credit) and credit notes with reasons, neither predating the
  invoice. One live invoice per hire, so damage cannot be charged
  twice.
- Credit control: customer payment terms, unpaid issued invoices
  counting against the credit limit when hires are reserved, a
  customer exposure report (live hire value plus unpaid invoices
  against the limit), ageing buckets, overdue-invoice reporting and
  customer statements with running balances. Customers cannot close
  while invoices are unpaid.
- Migration 4 adds invoices, invoice lines, payments, credit notes
  and customer payment terms, preserving existing data.

## [0.2.0] - 2023-12-24

### Added

- Crews with members and roles, and vehicles with kind, capacity and
  service status; neither can leave service with live jobs booked.
- Job diary — erect, dismantle, inspect, deliver, collect, repair —
  with crew/vehicle double-booking detection, hire-state rules per kind,
  rescheduling, cancellation, and an overdue-jobs report.
- Statutory inspections on the seven-day cycle: next due date set
  automatically, brought forward only with a reason, defects tracked by
  severity, due/overdue reporting including never-inspected hires, and a
  guard preventing hire closure with an open critical defect.
  Completing an inspect job can record the inspection atomically.
- `health` command reporting database, schema and integrity status
  (exit 2 when unhealthy), structured logging to stderr configured by
  `STANDFAST_LOG_FORMAT`/`STANDFAST_LOG_LEVEL`, and `.env.example`.
- Dockerfile with locked dependencies, a non-root user, a `/data`
  volume for the database, and a healthcheck.

## [0.1.0] - 2023-12-24

### Added

- SQLite store with append-only migrations, `BEGIN IMMEDIATE` write
  transactions, `0600` database permissions and an actor audit trail.
- Customers, sites and a component catalogue with derived stock
  availability (owned, damaged, lost and committed pools).
- Hire lifecycle — draft, reserved, on hire, off hired, closed,
  cancelled — with atomic stock reservation, credit-limit checks and
  returns accounting for returned, damaged and lost units.
- Weekly hire billing with a one-week minimum, damage and loss charges
  at replacement cost, and deposit handling, all in integer cents.
- CLI with text and JSON output and a documented exit-code contract
  (0 answered, 1 negative/partial, 2 unusable input).
- Stock, overdue, summary and audit reporting.

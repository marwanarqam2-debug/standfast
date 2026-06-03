# Dismantle planning

Striking a scaffold is planned like erecting it: sequenced,
weighted steps, a crew and vehicle, and an exact account of what
came back. A dismantle plan belongs to a live hire (on hire or
off-hired) and snapshots the components still outstanding when
the plan is created, so recovery is measured against what was
actually out, not against what the hire originally took.

## Plan and recovery snapshot

`dismantle add` records the hire, planned window, and optional
erection plan (which must belong to the same hire), site, crew
and vehicle. At creation each hire line's outstanding quantity —
quantity minus returned, damaged and lost — becomes a recovery
line with that issued quantity and a forecast defaulting to it.
`dismantle forecast` adjusts the forecast while the plan is a
draft, never above issued.

## Strike sequence

Steps are sequenced and weighted in basis points; an active
plan's weights sum to exactly 10000. Step kinds run in strike
order: guardrails, boards, ties, bracing, lifts, standards,
base, foundation, inspection, handover. `dismantle
reverse-erection` builds the sequence from the linked erection
plan in reverse order with the same weights, on an empty draft
only. Steps start, complete (late completion needs a delay
reason) and skip (with a reason) through the same sequenced-step
core as erection.

## Recovery and variance

While the plan is active, `dismantle recovery` records recovered,
damaged and lost units per component. Accounted units never
exceed issued units; the refusal states the exact excess.
Re-recording is an audited correction. Each line states variance
(recovered minus forecast) and shortfall (issued minus accounted)
exactly, and the plan totals aggregate them. Completion requires
every step resolved and every recovery line recorded; unrecorded
SKUs are named in the refusal. Draft or active plans can be
cancelled with a reason.

## Wiring

Dismantle plans are in data export (168 entities), metrics and
KPIs (59), doctor coherence checks (94: forecast and accounted
within issued, completed plans fully recorded, active and
completed weights sum to 10000), an overdue-plan reminder
template (51, record only), the dismantle-plan document (38
kinds) and local API methods (`dismantle.*`). Reports:
`report dismantle-recovery` (worst shortfall first, with recovery
rate in basis points) and `report dismantle-summary`.

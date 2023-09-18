# Waste, carbon and the yard gate

## Waste streams and consignments

Waste leaving a yard is a regulated movement: what stream, how
much, who carried it, where it went, under which transfer note.
Streams are operator-defined (`environment stream-add`) with a
category plus hazardous/recyclable flags. A consignment
(`environment consign`) freezes carrier, destination, destination
type, weight and cost at movement time, and can link the yard it
left and the incident that produced the waste (a spill cleanup,
storm damage) so environmental cost traces back to its cause.

- Weights are kilograms at the CLI (up to three decimals, exact to
  the gram) and grams in storage. Finer input is refused, never
  rounded.
- Hazardous streams require a carrier licence **and** a
  transfer-note reference; the consignment is refused without both.
- Mistakes are voided with a reason (`environment void`), never
  deleted, and void rows drop out of every total.

Reports: `waste-summary` (totals, diversion rate in basis points —
recycling + reuse weight over total weight, `null` when nothing
was consigned — hazardous weight, cost, and breakdowns by stream,
destination type and carrier) and `waste-monthly`.

## Carbon estimate

`report carbon` estimates CO2e from logged fuel: litres times the
`environment.diesel_co2_grams_per_litre` factor (default 2680 g/L,
the standard diesel combustion factor). The result is labelled an
estimate and states the factor and basis: it covers fuel burned,
not embodied carbon, electricity or non-diesel fuels. Completed
delivery distance is reported alongside, unconverted — turning
kilometres into carbon needs a vehicle assumption the system does
not make silently.

## Yard gate log

`gate enter` / `gate exit` record vehicles and visitors through a
yard gate, optionally linked to the delivery, job, fleet vehicle,
crew member or site they belong to. Times are local yard times to
the minute (`YYYY-MM-DDTHH:MM`).

- `gate on-site` is who/what is on site now — the evacuation list.
- A second entry for the same subject at the same yard while a
  movement is still open is refused: that is almost always a
  missed exit, and the record should say so.
- Visitor induction is advisory: when a site and escort member are
  recorded, the entry result reports the escort's induction state
  (`valid` / `expired` / `missing` / `not_checked`) with warnings.
  Recording never blocks on it — the gate records truthfully and a
  human acts on the warning.
- `report gate-overstays` lists movements beyond the
  `environment.gate_overstay_hours` threshold (default 12),
  still-open or closed; `report gate-summary` counts movements by
  kind/purpose with average dwell. Doctor flags movements open
  for over a week as probable missed exits.

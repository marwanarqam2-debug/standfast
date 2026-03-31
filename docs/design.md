# Scaffold design take-off

`standfast design takeoff` estimates the components for an independent
tied scaffold from its dimensions, so a quote can be priced and stock
checked before anyone commits to the job.

> **Estimating aid only — not structural certification.** The formulas
> below are transparent rules of thumb for quoting and stock planning.
> They do not check wind loading, tie pull-out strength, foundation
> bearing, standard buckling or any other structural requirement, and
> they are no substitute for a competent scaffold design to the
> applicable standard (for example TG20, or a bespoke design by a
> qualified engineer). The CLI prints this disclaimer with every
> take-off, in text and JSON.

## Inputs

| Input | Meaning | Default |
|---|---|---|
| `--facade-length` | Length along the building, metres | required |
| `--height` | Scaffold height, metres | required |
| `--bay-length` | Nominal bay length, metres | 2.0 |
| `--lift-height` | Height of each lift, metres | 2.0 |
| `--width` | Scaffold width (inner to outer standard), metres | 1.2 |
| `--boarded-lifts` | Lifts carrying a boarded platform | every lift |
| `--load-class` | `light` (75 kg/m²), `medium` (200 kg/m²), `heavy` (300 kg/m²) | medium |
| `--tie-pattern` | How ties pattern along and up the facade | alternate/alternate |

Invalid input fails loudly (exit 2) rather than being clamped: a facade
over 500 m, a lift over 2.5 m, more boarded lifts than lifts, or a bay
longer than the load class allows (light 3.0 m, medium 2.4 m, heavy
2.0 m) are all refused with a typed error code.

Tie patterns are `every_bay_every_lift`, `alternate_bay_every_lift`,
`every_bay_alternate_lift` and `alternate_bay_alternate_lift`.
"Alternate" means the first standard position (or lift) and every
second one after it.

## Formulas

Bays and lifts round **up** to whole numbers; a part bay still needs
its standards. The actual bay length is the facade shared equally
between the bays, so it is never longer than nominal. Boards across
the width round up to whole 225 mm boards.

With `B` bays, `L` lifts and `P` boarded lifts:

| Item | Quantity | Assumption |
|---|---|---|
| Standards | `2 × (B+1) × L` | Two rows, one tube per lift at each bay division |
| Ledgers | `2 × B × (L+1)` | Both rows, every lift plus a kicker lift at the base |
| Transoms | `(B+1) × L` | One across the width at each position, each lift |
| Boards | `B × P × boards across` | One board length per bay, whole boards across |
| Toe boards | `P × (B+2)` | Outer face and both ends of each boarded lift |
| Guardrails | `P × (2B+4)` | Top and mid rails, outer face and both ends |
| Diagonal bracing | `L × (ceil(B/4) + 2)` | One facade diagonal per lift per four bays, plus one at each end per lift |
| Ties | positions × levels | Per the tie pattern |
| Right-angle couplers | `2 × (ledgers + transoms + guardrails + ties)` | Two per joined tube |
| Swivel couplers | `2 × diagonals` | Diagonals meet standards at an angle |
| Sleeve couplers | `2 × (B+1) × (L-1)` | Standard joints between lifts; none on a single lift |
| Base plates | `2 × (B+1)` | One under every standard |
| Sole boards | `2 × (B+1)` | One under every base plate |

The inner face is the building, so it carries no toe boards or
guardrails in this layout. Access between lifts (ladders, stair
towers), debris netting, sheeting and loading bays are **not**
included; when fewer lifts are boarded than exist, the take-off warns
that access is missing.

## Weight, load and crew-hours

Tube items weigh by the length actually in the scaffold (48.3 mm steel
tube at 4.37 kg/m): standards run the full height, ledgers the facade
at every lift plus the kicker, transoms cross the width, guardrails
run the outer face and ends, diagonals are the hypotenuse of span and
lift height, and each tie is allowed a metre of tube. Boards weigh
4.3 kg/m. Fittings use fixed unit weights (right-angle coupler
1.1 kg, swivel 1.2 kg, sleeve 1.3 kg, base plate 1.6 kg, sole board
2.2 kg). The total is the transport planning number: divide by vehicle
capacity for loads, remembering boards and tubes pack differently.

Imposed load is the load-class rate times one boarded platform's area
— the load a single working lift is priced for, not a promise that
every boarded lift may carry it at once.

Erection crew-hours sum a handling time per component (standards,
ledgers and guardrails 3 minutes; transoms, boards, toe boards, base
plates and sole boards 2; diagonals 4; ties 5; couplers half a
minute). Dismantling is estimated at 60% of erection. Both are
planning figures for pricing labour lines on a quote, not a programme.

## Warnings

A take-off warns, in text and JSON, when the facade does not divide
into nominal bays, the top lift is part height, fewer lifts are
boarded than exist, whole boards overhang the width, or the scaffold
is over 20 m high (where tie pattern, wind and foundations need a
bespoke design rather than this estimate).

## Other design kinds

The facade take-off is one of eight design kinds. All share the same
result shape (items, weight, crew-hours, warnings, disclaimer) and
the same estimating rules: dimensions are exact decimals, bays and
lifts round up, boards are whole 225 mm boards, invalid input fails
loudly instead of being clamped. `standfast design kinds` lists
them with their spec fields.

| Kind | Command | What it prices |
|---|---|---|
| Birdcage | `design birdcage --length M --width M --height M` | A standards grid boarded at the top lift (more with `--boarded-lifts`), guardrails and toe boards around the full perimeter, no ties — it stands on its own base, and warns when height exceeds the smaller base dimension |
| Stair tower | `design stair-tower --height M` | Access tower: corner standards, treads at a 200 mm rise, boarded landings, perimeter guardrails, one tie per lift; `--flights-per-lift 2` for switchback. Priced for light (access) loading only |
| Loading bay | `design loading-bay --width M --depth M --height M` | Gated platform for landing materials: double-boarded top platform, doubled corner standards, gates, two ties per lift, heavy loading by default |
| Cantilever | `design cantilever --projection M --width M [--back-span M]` | Platform projecting from the building on needle beams. Ballast is computed from the overturning moment (imposed load plus a stated 25 kg/m² self-weight allowance, acting at half the projection) resisted at the back span with a factor of safety of 2, rounded up to whole 25 kg blocks; anchors are priced too. Projections over 3 m are refused |
| Temporary roof | `design temporary-roof --span M --length M [--pitch DEG] [--sheeting corrugated\|tarpaulin]` | Pitched roof over a building or scaffold: frames at bay centres (standards, roof beams, rafters), purlin rows, whole sheeting sheets over the slope area, ledgers, transoms, bracing and ties. Always warns with a wind-uplift estimate at a stated 0.5 kN/m² assumption — the tie-down design itself is bespoke. Pitch under 10° warns about ponding; spans over 15 m warn for bespoke beams |
| Propping | `design propping --length M --width M --height M --imposed-load KG_M2 [--prop-capacity KG] [--max-spacing M]` | Shoring grid under a slab or structure: the grid tightens row or column by row until the exact load per prop (total imposed load over prop count, kept as a fraction) is within the stated prop capacity. One head plate, base plate and sole board per prop, lacing ledgers/transoms at two levels, perimeter bracing. Warns that prop selection and foundation bearing need a competent design, and again above 6 m (buckling) or 90% utilisation |
| Chimney saddle | `design chimney-saddle --chimney-width M --chimney-depth M` | Boarded platform ringing a stack on a pitched roof, sole boards doubled to spread load, ladder included; roof pitch over 45° warns that this is beyond a rule of thumb |

## Saved designs

A take-off worth keeping can be saved with its spec and result
together, so a quote can be audited against the exact numbers
behind it:

```bash
python -m standfast --db yard.db --actor sam design save --name "Atrium birdcage" \
  --kind birdcage --spec-json '{"length_m": "6", "width_m": "4", "height_m": "6"}'
python -m standfast --db yard.db design list --status draft
python -m standfast --db yard.db design show 1
```

Revising a draft inserts the next revision and supersedes the old
row — history is never edited in place, and a superseded design
cannot be quoted. Finalising locks a design as the one to build
from. Two designs can be diffed item by item and total by total
with `design compare LEFT RIGHT`.

`quote from-saved-design DESIGN_ID` prices a saved design of any
kind into a draft quote (item-to-SKU mapping as for the facade,
with standard SKUs for treads, gates, ballast, anchors, needles,
ladders, roof beams, rafters, purlins, sheeting, props and head
plates), and the quote — and the hire it converts to — carry the
design link. `design trace DESIGN_ID` shows the whole chain:
revisions, quotes raised, hires converted. The `doctor` command
recomputes every saved design from its spec and flags any whose
stored result no longer matches.

## Design library

A finalised design can be frozen as a named library template
(`design template-add DESIGN_ID --name NAME`); draft and
superseded designs are refused, because a template must be a
design someone locked. The template stores the kind and spec
exactly as finalised and never changes afterwards.

`design template-instantiate TEMPLATE_ID --name NAME
[--overrides-json JSON]` saves a new draft design from the
template: overrides replace spec fields, a JSON `null` removes
an optional field, unknown fields and nulls for required fields
are refused, and the result is recomputed from the merged spec
— never copied from the template. Every instantiation is traced
(template, new design, overrides, who, when), a failed
instantiation records no use, and archiving a template blocks
further instantiation without touching designs already made.
`design template-usage` reports uses per template and kind and
names templates never used, so dead library entries are visible.

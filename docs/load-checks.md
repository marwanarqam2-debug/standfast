# Design load checks

Load checks are an **estimating aid, not structural
certification**. They apply transparent rules of thumb with
stated assumptions so an estimator can sanity-check leg bearing
and tie numbers while pricing; they do not replace a competent
scaffold design to the applicable standard (for example TG20
or a bespoke design by a qualified engineer). Every result,
CLI output and report document carries that disclaimer.

```sh
standfast load-check record --title "Bay 1 legs and ties" \
  --checked-on 2027-01-04 --total-load-kg 10000 --leg-count 10 \
  --ground-bearing-kpa 100 --tie-duty-class medium --tie-count 2 \
  --facade-area-m2 100 --wind-speed-ms 20 --solidity-bp 5000
standfast load-check list
standfast load-check show 1
standfast document load-check 1
```

## Leg bearing and spreader sizing

Leg load is total load shared evenly over the legs (no
eccentricity, no dynamic factor), converted at exactly
9.80665 m/s². Required spreader area is leg load in kN divided
by ground bearing in kPa; the required square spreader side is
ceiled to the next 50 mm. A proposed spreader side can be
assessed instead: bearing pressure under it and utilisation in
basis points of the ground bearing are reported exactly, and
the check passes only at or below 10000 bp.

## Ties and wind

Wind pressure uses the simplified 0.613 × v² relation (v in
m/s, pressure in Pa) over the facade area and stated solidity
in basis points — no gust, terrain or shape factors; the
estimate is labelled as such wherever it appears. Tie
allowable loads per duty class are estimating assumptions, not
values from any standard: light 3.5 kN, medium 6.25 kN, heavy
12.5 kN per tie. Required ties is the wind force divided by
the allowable, ceiled; the check passes when ties provided
meet the requirement.

## Records

Recording a check snapshots inputs and derived figures (exact
decimals stored as text, never floats), optionally linked to a
saved design, so the report document
(`document load-check ID`) renders the record exactly and never
recomputes a different answer from changed assumptions.
`notify load-check-reminders` queues one internal reminder per
recent failed check (record only; nothing is sent).

# Erection planning

An erection plan sequences the build of one scaffold: ordered steps
with planned and actual dates, an optional crew and kit per step,
and hold points that cannot complete without an inspection
sign-off. A plan may link the saved design, hire and site it builds.

## Plans and steps

Each step carries a progress weight in basis points. A plan stays
draft until its step weights sum to exactly 10000, so progress is
exact arithmetic, never an estimate typed into a box. Step kinds
are a closed list (`foundation`, `base`, `standards`, `lifts`,
`bracing`, `ties`, `boards`, `guardrails`, `inspection`,
`handover`, `other`).

```bash
python -m standfast --db yard.db --actor sam erection plan-add \
  --name "North elevation" --planned-start 2026-02-02 --planned-end 2026-02-13
python -m standfast --db yard.db --actor sam erection step-add 1 \
  --title "Base out" --kind base --planned-start 2026-02-02 \
  --planned-end 2026-02-03 --weight-bp 4000
python -m standfast --db yard.db --actor sam erection step-add 1 \
  --title "Lifts and inspection" --kind inspection \
  --planned-start 2026-02-04 --planned-end 2026-02-10 \
  --weight-bp 6000 --hold-point
python -m standfast --db yard.db --actor sam erection plan-activate 1
```

## Sequence and hold points

Steps run in sequence: a step cannot start while an earlier step is
unresolved, and the refusal names the blockers. A hold-point step
completes only with an inspection sign-off — a linked inspection
that passed or was advisory (a failed inspection signs off nothing,
and an inspection from a different hire than the plan's is refused),
or a named sign-off by someone other than the actor completing it.
Hold points cannot be skipped. Completing a step after its planned
end requires a delay reason recorded at the time, never
reconstructed later. Skipping a non-hold-point step requires a
reason; a plan can complete with progress below 10000bp when steps
were skipped, and the resolved weight (completed plus skipped) is
stated separately so the gap is plain.

```bash
python -m standfast --db yard.db --actor sam erection step-start 1
python -m standfast --db yard.db --actor sam erection step-complete 1
python -m standfast --db yard.db --actor sam erection step-start 2
python -m standfast --db yard.db --actor sam erection step-complete 2 \
  --signoff-by jo --delay-reason "High winds"
python -m standfast --db yard.db --actor sam erection plan-complete 1
```

## Reports and reminders

Progress is reported in basis points with overdue-step counts
relative to `--as-of`. The delay report lists late completions with
their recorded reasons alongside currently overdue steps. Steps due
or overdue on active plans queue an operations reminder naming hold
points (record only, never sent).

```bash
python -m standfast --db yard.db erection plan-list
python -m standfast --db yard.db report erection-progress
python -m standfast --db yard.db report erection-delays
python -m standfast --db yard.db report erection-hold-points
```

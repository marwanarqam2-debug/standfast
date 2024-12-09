# Inspection checklists

The statutory inspection cycle records pass/fail and defects.
Checklists add depth: a repeatable, item-by-item record of what
was actually checked, by whom, with photo evidence references.

```sh
standfast checklist template-standard
standfast checklist start --template-id 1 --hire-id 12 --started-on 2026-12-20
standfast checklist result 1 --sequence 1 --outcome pass
standfast checklist result 1 --sequence 4 --outcome fail --photo-path photos/tie-4.jpg --notes "tie loose"
standfast checklist complete 1 --completed-on 2026-12-20
standfast checklist trend-items
```

## Templates

A template is an ordered list of prompts, each with a severity
(minor, major or critical) and optional guidance.
`checklist template-standard` installs the standard ten-item template
idempotently — the same configured-data pattern as
certification requirements. Templates with inspections in
progress cannot gain items, so the list cannot change under an
inspector; retired templates keep their history but refuse new
inspections and edits.

## Running a checklist

A checklist starts against an on-hire hire only, from a
non-empty active template. Each item gets one outcome — pass,
fail or na — recorded by sequence number; re-recording a
sequence replaces that item's outcome. A photo reference is a
**path only**: the evidence file is never copied into the
database, so the record points at the yard's own photo store.

Completion requires every item answered; missing sequences are
named in the refusal, never defaulted. The result is derived,
not chosen:

- any major or critical failure → **fail**;
- minor failures only → **advisory**;
- otherwise → **pass**.

Completing records the ordinary statutory inspection (next due
seven days later) with one defect per failed item, linked back
to the checklist result, so open-critical guards on hire close
keep working unchanged. A checklist that will not finish can be
abandoned with a reason; abandoned and completed checklists
refuse further results.

## Trends

`checklist trend-items`, `trend-customers` and `trend-sites`
report failure rates in basis points over completed checklists
— applicable items only (na excluded), `null` when nothing was
applicable, never a fake zero. A stale-checklist reminder queues
weekly for inspections still in progress after seven days.

# Scaffold tags

A scaffold tag is the green/amber/red card hung on one structure
of a hire. The colour is **derived, never chosen**: it is a
reading of the hire's latest statutory inspection and its open
defects on the assessment date, so a tag cannot say green over a
scaffold the inspection record condemns.

```sh
standfast scaffold-tag add --hire-id 3 --label North --issued-on 2026-12-03
standfast scaffold-tag list --kind red
standfast scaffold-tag reassess 1 --as-of 2026-12-10
standfast scaffold-tag reassess-all --as-of 2026-12-10
standfast scaffold-tag report --as-of 2026-12-10
standfast document scaffold-tag 1
standfast scaffold-tag retire 1 --retired-on 2027-01-15 --reason struck
```

## Derivation

- **Red — do not use.** An open critical defect, a failed latest
  inspection, an inspection overdue on an on-hire hire, or no
  inspection at all once the hire has started.
- **Amber — use with caution.** An open major defect, minor
  defects still open, an inspection due within two days, or no
  inspection yet on a hire that has not started.
- **Green — safe to use.** Latest inspection passed, nothing
  serious open, next inspection not due within two days.

Every reason that applies is stored with the assessment, worst
first. Issuing and reassessing append a history row; history is
never rewritten, and the doctor checks that each tag's current
colour matches its latest assessment. Labels are unique among a
hire's active tags (one card per structure); retiring a tag
frees its label.

## The do-not-use gate

While any active tag on a hire is red, starting an erect,
deliver or collect job on that hire is refused with error code
`scaffold_tag_red`, naming the tags. Inspect, repair and
dismantle jobs — the remedy — can still start. The stored
colour is the gate: it changes only through a reassessment, so
whoever reassessed owns the reading. The report counts active
tags by colour, names every red tag, and counts stale
assessments (latest assessment before the report date) so a
reader knows the reading may have moved.

Recording an inspection or resolving a defect reassesses the
hire's active tags in the same transaction, appending history
only when the colour or its reasons change. The amber window is
the `tags.amber_due_within_days` setting (default 2, range
0–7). A hire's tags and open disputes appear on `hire show`.

Red tags queue a weekly internal reminder (`notify
tag-reminders`, record only). Tags and their history join the
JSON export, the metrics snapshot, KPI snapshots
(`red_scaffold_tags`), and the API (`tag.*`).

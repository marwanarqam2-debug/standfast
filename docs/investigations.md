# Incident investigations

An investigation is the formal record behind an incident's root
cause: who led it, what evidence was gathered, what it concluded,
what it recommended, and who signed it off. It exists so a root
cause is never just a sentence someone typed — it is backed by
evidence and reviewed by someone other than the people who produced
it.

## Lifecycle

```
open ──conclude──▶ concluded ──sign-off──▶ signed_off
  │
  └──cancel──▶ cancelled
```

- **Open** (`investigation open --incident-id ID --title TEXT
  --lead-investigator TEXT --opened-on DATE --due-on DATE`): one
  live investigation per
  incident; opening moves an open incident to `investigating` in the
  same transaction. A closed incident cannot be investigated, and an
  investigation cannot predate its incident.
- **Evidence** (`investigation evidence ID --kind KIND
  --description TEXT --collected-by TEXT --collected-on DATE
  [--reference-path PATH]`): append-only. Kinds
  are `photo`, `document`, `statement`, `measurement`, `record`,
  `other`. Only the reference path is stored — Standfast does not
  copy or host evidence files. Evidence cannot predate the incident
  and can only be added while the investigation is open.
- **Conclude** (`investigation conclude ID --concluded-on DATE
  --root-cause-category CATEGORY --root-cause-detail TEXT
  --findings-summary TEXT`): requires at least one evidence item. Categories
  are a closed list: `equipment`, `procedure`, `training`,
  `supervision`, `environment`, `human_factors`, `design`,
  `maintenance`, `other`.
- **Recommendations** (`investigation recommend ID --description
  TEXT --owner TEXT --due-on DATE [--priority
  low|medium|high|critical]`): each one is either converted
  (`investigation action RECOMMENDATION_ID --actioned-on DATE`)
  into a corrective
  action on the incident — where the existing overdue reporting and
  incident-closure gate see it — or rejected with a reason
  (`investigation reject RECOMMENDATION_ID --reason TEXT
  --rejected-on DATE`).
- **Sign-off** (`investigation sign-off ID --signed-off-on DATE`):
  segregated. The signer must be neither the lead nor the concluder
  (enforced in the service and in the schema), and every
  recommendation must be decided first. On sign-off the root cause
  is written onto the incident if — and only if — the incident has
  none recorded; an existing root cause is never overwritten.
- **Cancel** (`investigation cancel ID --cancelled-on DATE --reason
  TEXT`): only while open; frees the incident for a replacement
  investigation.

## Reports

- `investigation summary` / `report investigations`: counts by
  status, live and overdue investigations, evidence volume,
  recommendations by status, the sign-off rate in basis points
  (`null` with the denominator stated when nothing has concluded),
  and major/fatal incidents with no investigation at all.
- `investigation root-causes` / `report root-causes`: category
  shares in basis points over concluded and signed-off
  investigations only — open work never dilutes the picture.
- `investigation ageing` / `report investigation-ageing`: live
  investigations oldest first with days open and overdue flags, plus
  undecided recommendations.
- `notify investigation-reminders` queues `investigation_overdue`
  and `recommendation_undecided` notifications, deduplicated per
  record per ISO week. Record only; nothing is sent anywhere.
- `document investigation ID` renders the investigation report
  (evidence table, findings, recommendations) as text, HTML or JSON,
  numbered on save like every other document.

Overdue means live with a due date before the as-of date; it is
derived, never stored.

# Portal access grants

A portal access grant states what one customer contact may see,
for how long. It is **record only**, like the packs themselves:
Standfast serves nothing and sends nothing. The grant is the
permission record behind a generated pack — when a pack is
generated under a grant, only the sections the grant permits are
included, the withheld sections are named in the result, and the
access is written to the access log.

```sh
standfast portal grant-add --customer-id 3 --contact-name "Jo Smith" --contact-email jo@example.com --sections hires,invoices --valid-from 2027-01-01 --valid-to 2027-06-30
standfast portal grant-list --as-of 2027-02-01
standfast portal grant-check 1 --sections hires --as-of 2027-02-01
standfast portal generate 1 --generated-on 2027-02-01 --grant-id 1
standfast portal grant-expiring --as-of 2027-06-01 --within-days 30
standfast portal access-summary --as-of 2027-06-01
standfast portal access-log --grant-id 1
standfast portal grant-revoke 1 --reason "contact left" --revoked-on 2027-06-15
```

## Rules

Sections are the same closed pack vocabulary (`hires`,
`invoices`, `inspections`, `requests`, `balance`, `contracts`);
unknown, duplicate or empty lists are refused. The validity
window is inclusive at both ends, and the derived state is
`pending` before it, `active` inside it, `expired` after it, or
`revoked` once revoked with a reason. Expiry is never extended
silently: renewal is a new grant, and an active grant for the
same customer and contact email may not overlap an existing one,
so two live permissions for one contact cannot disagree.

## Checking and generation

`grant-check` answers allowed or denied — a denial is an answer
(exit 0 with the reason stated), not an error — and logs either
outcome. Generating a pack with `--grant-id` intersects the
pack's sections with the grant's permitted sections, in pack
order, and reports what was withheld. A denied generation
(expired, revoked, wrong customer, or no permitted section in
common) refuses with exit 2, does not advance the pack schedule,
and still writes the denial to the access log: the log is
evidence, so it is committed even though the generation is not.
Generating without a grant keeps the original behaviour; grants
are opt-in.

The access summary counts checks, denials and generations per
grant, including grants never used (zeroes, not absence), so a
grant issued and forgotten is visible. Expiring grants feed a
record-only reminder and a derived compliance obligation due on
the expiry date. A grant letter document (`document portal-grant`)
states the contact, sections, window and access log for the
customer file.

# Customer onboarding

Onboarding is the gate before a customer exists. A case holds
a prospective customer's details — contact, requested credit
limit in exact cents, payment terms, and optionally the first
site — while three checks are recorded. Nothing in the
customer register moves until activation, so a prospect who
fails checks never becomes a half-created account.

```sh
standfast onboarding open --company-name "Acme Scaffolds Ltd" \
  --opened-on 2026-12-26 --credit-limit 5000.00 --site-name "Riverside yard"
standfast onboarding check 1 --check-kind credit_check --outcome pass \
  --detail "clean, two trade references" --checked-on 2026-12-27
standfast onboarding check 1 --check-kind insurance_certificate --outcome pass \
  --detail "certificate seen, expires 2027-06-30" --checked-on 2026-12-27
standfast onboarding check 1 --check-kind site_survey --outcome waived \
  --detail "existing yard, surveyed last year" \
  --evidence-ref SURVEY-2025-114 --checked-on 2026-12-27
standfast onboarding approve 1 --approved-on 2026-12-28   # not the opener
standfast onboarding activate 1 --activated-on 2026-12-29
```

## Checks, approval, activation

The check kinds are credit check, insurance certificate and
site survey; outcomes are pass, fail or waived, and a waiver
must cite its evidence. The latest record of each kind is the
one that counts, so a failed check can be re-run and
superseded without erasing the failure from the record.
Approval requires every kind to stand at pass or waived and
is segregated from whoever opened the case; rejection is
segregated too and creates nothing. Withdrawal is the
opener's alone.

Activation creates the customer and, when named, the first
site in the same transaction as the case update: either the
account exists whole or not at all, and activation is
once-only. The requested credit limit and payment terms are
snapshotted onto the customer exactly as approved.

`onboarding summary` (also `report onboarding`) gives the
funnel by status, check outcomes by kind, the approval rate
in basis points (`null` until something is decided) and live
cases with their ages. `notify onboarding-reminders` queues
a record-only reminder for cases live fourteen days or more.
The doctor checks that every approved case is segregated with
all checks passing, and that activated cases created their
customer and site coherently.

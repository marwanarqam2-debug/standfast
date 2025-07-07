# Internal quality audits

An audit is scheduled against exactly one scope — a yard, a
site, a customer, or a named process — carried out by a named
auditor, and closed by someone else. The staging is the point:
schedule, start, raise findings while the work is in progress,
complete the fieldwork, then close only when every finding is
settled. An audit that closes over live corrective actions is
a filing exercise, not assurance.

```sh
standfast quality-audit schedule --title "Goods-in checks" --scope-kind process \
  --process-name goods-in --auditor sam --scheduled-on 2026-12-28 --due-on 2026-12-30
standfast quality-audit start 1 --started-on 2026-12-28
standfast quality-audit finding-add 1 --category storage --severity major \
  --description "tubes stored on the walkway" --requirement-ref HS-4.2
standfast quality-audit action-add 1 --description "clear and mark the walkway" \
  --owner jo --due-on 2027-01-05
standfast quality-audit action-complete 1 --completed-on 2027-01-03 \
  --completion-note "walkway clear"
standfast quality-audit action-verify 1 --verified-on 2027-01-04 \
  --verification-note "markings renewed"   # not the completer
standfast quality-audit finding-close 1 --closed-on 2027-01-04 \
  --closure-evidence "verified action"
standfast quality-audit complete 1 --completed-on 2026-12-29
standfast quality-audit close 1 --closed-on 2027-01-05   # not the completer
```

## Findings and actions

Severity is a closed list: observation, minor, major,
critical. A finding may link to the incident or inspection
defect behind it, so the audit trail joins the existing
record instead of duplicating it. Corrective actions hang off
findings with an owner and a due date; completion and
verification are separate stated steps by different people,
and a finding closes only once every action on it is verified
or cancelled (with a reason). Acceptance — living with an
observation, evidence stated — is refused for critical
findings: those must be corrected or the audit stays open.

## Reports and reminders

`quality-audit summary` gives the live position: audits,
findings and actions by status and severity, open critical
findings, closure and verification rates in basis points
(`null` over a zero denominator, never an invented rate),
overdue actions and overdue audits. `quality-audit trend
--from --to` groups findings by month and severity and counts
repeat categories across audits, so a finding that keeps
coming back reads as a pattern. `notify
corrective-action-reminders` queues one record-only reminder
per overdue action, idempotently. The doctor checks closure
segregation, verified-action segregation, and that no settled
finding sits over a live action.

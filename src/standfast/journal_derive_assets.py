"""Journal derivation: hire-purchase, depreciation, pay runs.

Hire-purchase posting rules:

* activation: Dr hire-purchase receivable (financed + interest),
  Dr customer deposits (deposit, releasing the liability booked
  when the deposit was paid), Cr hire revenue (cash price), Cr
  interest income (total interest). Interest is recognised up
  front because the schedule freezes it at activation; the memo
  states that plainly rather than pretending to accrue it.
* deposit payment: Dr cash, Cr customer deposits.
* instalment / settlement payment: Dr cash, Cr hire-purchase
  receivable.
* early settlement: the rebate (receivable still owed minus the
  settlement figure) reverses interest income: Dr interest
  income, Cr hire-purchase receivable, so the receivable closes
  at exactly zero.

Depreciation: Dr depreciation expense, Cr accumulated
depreciation, dated the last day of the period month.

Damage waivers: premium Dr accounts receivable, Cr waiver
income, dated attachment; claim offset Dr waiver claims
expense, Cr accounts receivable, dated the claim (the offset
reduces what the customer owes for the damage).

Settled disposal lots: Dr cash (proceeds), Dr accumulated
depreciation, Cr fixed assets at cost, and the gain/loss to its
own account (credit for a gain, debit for a loss), dated the
settlement date. Only settled lots derive -- an awarded lot is
a promise, not money.
"""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date

from standfast.accounts import system_account_id
from standfast.journal_derive import Candidate, signed_line
from standfast.store import fetch_all, fetch_one


def hp_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    cash = system_account_id(conn, "cash")
    receivable = system_account_id(conn, "hp_receivable")
    deposits = system_account_id(conn, "customer_deposits")
    revenue = system_account_id(conn, "hire_revenue")
    interest = system_account_id(conn, "interest_income")
    candidates: list[Candidate] = []
    agreements = fetch_all(
        conn,
        "SELECT * FROM hp_agreements WHERE activated_on IS NOT NULL ORDER BY id",
    )
    for agreement in agreements:
        candidates.append(
            Candidate(
                "hp_agreement",
                int(agreement["id"]),
                f"hp_agreement:{agreement['id']}",
                date.fromisoformat(str(agreement["activated_on"])),
                f"Hire-purchase {agreement['reference']} activated"
                " (interest recognised at activation, per frozen schedule)",
                [
                    signed_line(receivable, int(agreement["total_payable_cents"])),
                    signed_line(deposits, int(agreement["deposit_cents"])),
                    signed_line(revenue, -int(agreement["cash_price_cents"])),
                    signed_line(interest, -int(agreement["total_interest_cents"])),
                ],
            )
        )
        if agreement["status"] == "settled" and agreement["settlement_cents"] is not None:
            paid = fetch_one(
                conn,
                "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM hp_payments"
                " WHERE agreement_id = ? AND kind = 'instalment'",
                (agreement["id"],),
            )
            owed_before = int(agreement["total_payable_cents"]) - int(paid["total"] if paid else 0)
            rebate = owed_before - int(agreement["settlement_cents"])
            if rebate != 0:
                candidates.append(
                    Candidate(
                        "hp_settlement",
                        int(agreement["id"]),
                        f"hp_settlement:{agreement['id']}",
                        date.fromisoformat(str(agreement["settled_on"])),
                        f"Hire-purchase {agreement['reference']} early-settlement"
                        " rebate reversing interest income",
                        [signed_line(interest, rebate), signed_line(receivable, -rebate)],
                    )
                )
    for payment in fetch_all(
        conn,
        "SELECT p.*, a.reference AS agreement_reference FROM hp_payments p"
        " JOIN hp_agreements a ON a.id = p.agreement_id ORDER BY p.id",
    ):
        amount = int(payment["amount_cents"])
        credit_account = deposits if payment["kind"] == "deposit" else receivable
        candidates.append(
            Candidate(
                "hp_payment",
                int(payment["id"]),
                f"hp_payment:{payment['id']}",
                date.fromisoformat(str(payment["paid_on"])),
                f"Hire-purchase {payment['agreement_reference']} {payment['kind']} payment",
                [signed_line(cash, amount), signed_line(credit_account, -amount)],
            )
        )
    return candidates


def depreciation_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    expense = system_account_id(conn, "depreciation_expense")
    accumulated = system_account_id(conn, "accumulated_depreciation")
    candidates: list[Candidate] = []
    for entry in fetch_all(
        conn,
        "SELECT d.*, a.reference AS asset_reference, a.name AS asset_name"
        " FROM depreciation_entries d JOIN assets a ON a.id = d.asset_id"
        " ORDER BY d.id",
    ):
        year, month = (int(part) for part in str(entry["period_month"]).split("-"))
        entry_date = date(year, month, calendar.monthrange(year, month)[1])
        amount = int(entry["amount_cents"])
        candidates.append(
            Candidate(
                "depreciation",
                int(entry["id"]),
                f"depreciation:{entry['id']}",
                entry_date,
                f"Depreciation {entry['asset_reference']} {entry['asset_name']}"
                f" for {entry['period_month']}",
                [signed_line(expense, amount), signed_line(accumulated, -amount)],
            )
        )
    return candidates


def pay_run_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    """Paid pay runs: Dr payroll expense, Cr wages/deductions payable."""
    expense = system_account_id(conn, "payroll_expense")
    wages = system_account_id(conn, "wages_payable")
    deductions = system_account_id(conn, "deductions_payable")
    candidates: list[Candidate] = []
    for run in fetch_all(conn, "SELECT * FROM pay_runs WHERE status = 'paid' ORDER BY id"):
        candidates.append(
            Candidate(
                "pay_run",
                int(run["id"]),
                f"pay_run:{run['id']}",
                date.fromisoformat(str(run["pay_date"])),
                f"Pay run {run['reference']} paid ({run['payment_method']})",
                [
                    signed_line(expense, int(run["gross_cents"])),
                    signed_line(wages, -int(run["net_cents"])),
                    signed_line(deductions, -int(run["deductions_cents"])),
                ],
            )
        )
    return candidates


def disposal_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    lots = fetch_all(
        conn,
        "SELECT * FROM disposal_lots WHERE status = 'settled' ORDER BY id",
    )
    if not lots:
        return []
    cash = system_account_id(conn, "cash")
    accumulated = system_account_id(conn, "accumulated_depreciation")
    fixed_assets = system_account_id(conn, "fixed_assets")
    gain_loss_account = system_account_id(conn, "disposal_gain_loss")
    candidates: list[Candidate] = []
    for lot in lots:
        proceeds = int(lot["proceeds_cents"] or 0)
        cost = int(lot["cost_cents"] or 0)
        accumulated_cents = int(lot["accumulated_cents"] or 0)
        gain_loss = int(lot["gain_loss_cents"] or 0)
        candidates.append(
            Candidate(
                "disposal_lot",
                int(lot["id"]),
                f"disposal_lot:{lot['id']}",
                date.fromisoformat(str(lot["settled_on"])),
                f"Disposal lot {lot['reference']} {lot['title']} settled"
                f" ({lot['payment_reference']})",
                [
                    signed_line(cash, proceeds),
                    signed_line(accumulated, accumulated_cents),
                    signed_line(fixed_assets, -cost),
                    signed_line(gain_loss_account, -gain_loss),
                ],
            )
        )
    return candidates


def waiver_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    receivable = system_account_id(conn, "accounts_receivable")
    income = system_account_id(conn, "waiver_income")
    expense = system_account_id(conn, "waiver_claims_expense")
    candidates: list[Candidate] = []
    for waiver in fetch_all(conn, "SELECT * FROM hire_waivers ORDER BY id"):
        premium = int(waiver["premium_cents"])
        candidates.append(
            Candidate(
                "waiver_premium",
                int(waiver["id"]),
                f"waiver_premium:{waiver['id']}",
                date.fromisoformat(str(waiver["attached_on"])),
                f"Damage waiver {waiver['reference']} premium",
                [signed_line(receivable, premium), signed_line(income, -premium)],
            )
        )
    for claim in fetch_all(
        conn,
        "SELECT c.*, w.reference AS waiver_reference FROM waiver_claims c"
        " JOIN hire_waivers w ON w.id = c.hire_waiver_id ORDER BY c.id",
    ):
        offset = int(claim["offset_cents"])
        candidates.append(
            Candidate(
                "waiver_claim",
                int(claim["id"]),
                f"waiver_claim:{claim['id']}",
                date.fromisoformat(str(claim["claim_on"])),
                f"Damage waiver {claim['waiver_reference']} claim {claim['reference']} offset",
                [signed_line(expense, offset), signed_line(receivable, -offset)],
            )
        )
    return candidates

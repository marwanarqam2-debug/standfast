"""Doctor checks for journal, payroll and erection integrity.

Split from :mod:`standfast.doctor` so neither module grows past
the size cap; the spec shape is doctor's ``CheckSpec`` tuple of
(name, counting SQL, ok detail, problem detail with ``{n}``).
"""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

FINANCE_SPECS: tuple[CheckSpec, ...] = (
    (
        "journal_entries_balanced",
        "SELECT COUNT(*) AS n FROM (SELECT e.id FROM journal_entries e"
        " JOIN journal_lines l ON l.entry_id = e.id GROUP BY e.id"
        " HAVING SUM(l.debit_cents) != SUM(l.credit_cents)"
        " OR SUM(l.debit_cents) != e.total_cents OR COUNT(*) < 2)",
        "every journal entry balances and matches its total",
        "{n} journal entr(ies) unbalanced or mismatching their total",
    ),
    (
        "journal_locked_periods_untouched",
        "SELECT COUNT(*) AS n FROM journal_entries e"
        " JOIN journal_periods p ON p.period_month = substr(e.entry_date, 1, 7)"
        " WHERE p.status = 'locked' AND e.created_at > p.locked_at",
        "no journal entry was posted into a locked period",
        "{n} journal entr(ies) posted after their period was locked",
    ),
    (
        "pay_run_totals_reconcile",
        "SELECT COUNT(*) AS n FROM pay_runs r WHERE r.status != 'cancelled'"
        " AND (r.gross_cents != COALESCE((SELECT SUM(l.gross_cents)"
        "   FROM pay_run_lines l WHERE l.pay_run_id = r.id), 0)"
        " OR r.net_cents != COALESCE((SELECT SUM(l.net_cents)"
        "   FROM pay_run_lines l WHERE l.pay_run_id = r.id), 0)"
        " OR r.deductions_cents != COALESCE((SELECT SUM(d.amount_cents)"
        "   FROM pay_run_line_deductions d"
        "   JOIN pay_run_lines l ON l.id = d.pay_run_line_id"
        "   WHERE l.pay_run_id = r.id), 0))",
        "every pay run reconciles to its lines and deductions",
        "{n} pay run(s) whose totals do not reconcile to their lines",
    ),
    (
        "erection_weights_exact",
        "SELECT COUNT(*) AS n FROM erection_plans p"
        " WHERE p.status IN ('active', 'completed')"
        " AND COALESCE((SELECT SUM(s.weight_bp) FROM erection_steps s"
        "   WHERE s.plan_id = p.id), 0) != 10000",
        "every active/completed erection plan weights sum to 10000bp",
        "{n} erection plan(s) whose step weights do not sum to 10000bp",
    ),
    (
        "erection_hold_points_signed",
        "SELECT COUNT(*) AS n FROM erection_steps"
        " WHERE hold_point = 1 AND status = 'completed'"
        " AND inspection_id IS NULL AND signoff_by IS NULL",
        "every completed hold point carries an inspection sign-off",
        "{n} completed hold point(s) without a sign-off",
    ),
)

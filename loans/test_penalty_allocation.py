"""
Tests for payment allocation to schedule rows and for the penalty guards.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from loans.allocation import allocate_to_entry, outstanding_components
from loans.penalties import assess_schedule_penalty

D = Decimal


def make_entry(**overrides):
    values = dict(
        principal_due=D("70"),
        interest_due=D("30"),
        penalty_due=D("0"),
        penalty_paid=D("0"),
        amount_paid=D("0"),
        total_payment=D("100"),
        status="PENDING",
        paid_date=None,
        due_date=date(2026, 1, 1),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class AllocationTests(SimpleTestCase):
    def test_second_payment_does_not_recount_interest_or_principal(self):
        entry = make_entry()

        first = allocate_to_entry(entry, D("50"))
        self.assertEqual((first.principal, first.interest, first.penalty), (D("20"), D("30"), D("0")))
        self.assertEqual(entry.status, "PARTIAL")

        second = allocate_to_entry(entry, D("50"))
        # Only 50 is left on the installment; interest is already settled.
        self.assertEqual(second.applied, D("50"))
        self.assertEqual((second.principal, second.interest), (D("50"), D("0")))
        self.assertEqual(second.unused, D("0"))
        self.assertTrue(second.fully_paid)
        self.assertEqual(entry.status, "PAID")

        # Across both payments the installment is paid exactly once.
        self.assertEqual(entry.amount_paid, D("100"))

    def test_penalty_is_paid_before_interest_and_principal(self):
        entry = make_entry(penalty_due=D("10"))
        result = allocate_to_entry(entry, D("15"))
        self.assertEqual((result.penalty, result.interest, result.principal), (D("10"), D("5"), D("0")))
        self.assertEqual(entry.penalty_paid, D("10"))
        self.assertEqual(entry.status, "PARTIAL")

    def test_row_is_paid_only_when_penalty_is_covered_too(self):
        entry = make_entry(penalty_due=D("10"))
        # 110 owed in total (100 installment + 10 penalty).
        short = allocate_to_entry(entry, D("100"))
        self.assertEqual(short.applied, D("100"))
        self.assertFalse(short.fully_paid)
        self.assertEqual(entry.status, "PARTIAL")

        rest = allocate_to_entry(entry, D("10"))
        self.assertEqual(rest.applied, D("10"))
        self.assertTrue(rest.fully_paid)
        self.assertEqual(entry.status, "PAID")

    def test_unused_amount_is_returned_when_installment_is_settled(self):
        entry = make_entry()
        result = allocate_to_entry(entry, D("130"))
        self.assertEqual(result.applied, D("100"))
        self.assertEqual(result.unused, D("30"))

    def test_breakdown_always_matches_amount_applied(self):
        entry = make_entry(penalty_due=D("12"))
        applied_total = D("0")
        penalty_total = D("0")
        for amount in ("17", "33", "5", "80"):
            owed_before = outstanding_components(entry).total
            result = allocate_to_entry(entry, D(amount))
            self.assertEqual(result.applied, min(D(amount), owed_before))
            self.assertEqual(result.applied, result.penalty + result.interest + result.principal)
            applied_total += result.applied
            penalty_total += result.penalty
            # Row bookkeeping agrees with everything applied so far.
            self.assertEqual(entry.amount_paid, applied_total)
            self.assertEqual(entry.penalty_paid, penalty_total)
        self.assertEqual(applied_total, D("112"))  # 100 installment + 12 penalty
        self.assertEqual(entry.status, "PAID")


class PenaltyGuardTests(SimpleTestCase):
    def setUp(self):
        self.loan = SimpleNamespace(
            status="ACTIVE",
            penalty_enabled=True,
            penalty_rate_monthly=D("0"),
            penalty_frequency="DAILY",
        )
        self.settings = SimpleNamespace(penalties_enabled=True, grace_period_days=0)
        self.entry = make_entry(due_date=date(2026, 1, 1), penalty_periods_processed=0)

    def test_zero_rate_does_not_consume_overdue_periods(self):
        charged = assess_schedule_penalty(self.entry, self.loan, date(2026, 1, 11), self.settings)
        self.assertEqual(charged, D("0"))
        self.assertEqual(self.entry.penalty_periods_processed, 0)

        # Once the rate is corrected, the same overdue days are charged.
        self.loan.penalty_rate_monthly = D("2")
        charged = assess_schedule_penalty(self.entry, self.loan, date(2026, 1, 11), self.settings)
        self.assertEqual(self.entry.penalty_periods_processed, 10)
        self.assertEqual(charged, D("20.00"))  # balance 100 * 2% * 10 overdue days

    def test_ineligible_loan_status_does_not_consume_periods(self):
        self.loan.penalty_rate_monthly = D("2")
        self.loan.status = "CLOSED"
        charged = assess_schedule_penalty(self.entry, self.loan, date(2026, 1, 11), self.settings)
        self.assertEqual(charged, D("0"))
        self.assertEqual(self.entry.penalty_periods_processed, 0)
"""
loans/penalties.py
==================
Late-payment penalty assessment shared by the payment flow and the loan
detail view, so both apply exactly the same rules.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Loan, LoanSchedule
from .utils import calculate_penalty, penalty_periods_elapsed

ZERO = Decimal("0")
OPEN_SCHEDULE_STATUSES = ("PENDING", "OVERDUE", "PARTIAL")
PENALTY_ELIGIBLE_LOAN_STATUSES = ("ACTIVE", "RESTRUCTURED")


def resolve_penalty_rate(product, company_settings, penalty_enabled):
    """
    Penalty rate to store on a loan. Uses the product's rate, falling back to
    the company's default_penalty_rate when the product has none (0 or blank),
    so an enabled penalty never silently charges 0%.
    """
    if not penalty_enabled:
        return ZERO
    rate = getattr(product, "penalty_rate_monthly", None) or ZERO
    if rate <= ZERO:
        rate = company_settings.default_penalty_rate or ZERO
    return Decimal(rate)


def _loan_can_accrue_penalty(loan):
    """
    Loan-level conditions that must hold before any period is marked as
    processed. A period marked while the rate is 0% or the loan is not
    eligible could never be charged later, so these checks come first.
    """
    return loan.status in PENALTY_ELIGIBLE_LOAN_STATUSES and loan.penalty_rate_monthly > ZERO


def assess_schedule_penalty(entry, loan, as_of, company_settings):
    """
    Accrue penalty on one schedule row for overdue days up to `as_of`.
    Mutates entry.penalty_due and entry.penalty_periods_processed; the caller
    saves the entry. Returns the newly accrued amount.

    Used by the payment flow and by accrue_overdue_penalties, so both apply
    the same rules.
    """
    if not _loan_can_accrue_penalty(loan):
        return ZERO

    days_overdue = max(
        (as_of - entry.due_date).days - company_settings.grace_period_days,
        0,
    )
    periods_overdue = penalty_periods_elapsed(days_overdue, loan.penalty_frequency)
    if periods_overdue <= entry.penalty_periods_processed:
        return ZERO

    # Penalties switched off (company or loan level) still advance the period
    # counter without charging, so turning them back on never back-charges.
    previous_periods = entry.penalty_periods_processed
    entry.penalty_periods_processed = periods_overdue
    if not company_settings.penalties_enabled or not loan.penalty_enabled:
        return ZERO

    amount_paid_toward_installment = max(
        entry.amount_paid - entry.penalty_paid,
        ZERO,
    )
    overdue_balance = max(
        entry.total_payment - amount_paid_toward_installment,
        ZERO,
    )
    newly_accrued = calculate_penalty(
        overdue_balance,
        loan.penalty_rate_monthly,
        days_overdue,
        loan.penalty_frequency,
        periods_already_assessed=previous_periods,
    )
    entry.penalty_due += newly_accrued
    return newly_accrued


def accrue_overdue_penalties(loan, company_settings, as_of=None):
    """
    Bring a loan's overdue installments up to date as of `as_of` (today by
    default). Only rows whose due date has passed are touched, so this is
    a no-op for loans with nothing overdue. Returns the total penalty newly
    added to the loan, and updates loan.outstanding_balance to match.
    """
    if not (company_settings.penalties_enabled and loan.penalty_enabled):
        return ZERO
    if not _loan_can_accrue_penalty(loan):
        return ZERO

    as_of = as_of or timezone.localdate()
    total = ZERO
    with transaction.atomic():
        locked_loan = Loan.objects.select_for_update().get(pk=loan.pk)
        entries = list(
            LoanSchedule.objects.select_for_update()
            .filter(
                loan=locked_loan,
                status__in=OPEN_SCHEDULE_STATUSES,
                due_date__lt=as_of,
            )
            .order_by("period_number")
        )
        for entry in entries:
            old_periods = entry.penalty_periods_processed
            total += assess_schedule_penalty(entry, locked_loan, as_of, company_settings)
            if entry.penalty_periods_processed != old_periods:
                entry.save(update_fields=["penalty_due", "penalty_periods_processed"])

        if total:
            locked_loan.outstanding_balance += total
            locked_loan.save(update_fields=["outstanding_balance", "updated_at"])

    loan.outstanding_balance = locked_loan.outstanding_balance
    return total
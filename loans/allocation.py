"""
loans/allocation.py
===================
Allocation of a payment to a single repayment-schedule row.

Order of application for every installment: penalty, then interest, then
principal. The amount still owed on each component is derived from what has
already been paid, so a payment never re-counts money that an earlier
partial payment already covered.

This module deliberately imports nothing from Django so that it can be
unit-tested in isolation.

Bookkeeping invariant on LoanSchedule rows (maintained by this module):
    amount_paid  = penalty_paid + interest paid + principal paid
    amount due   = total_payment + penalty_due - amount_paid
where total_payment = principal_due + interest_due for generated schedules.
"""

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal("0")


def _pos(value):
    return value if value > ZERO else ZERO


@dataclass(frozen=True)
class OutstandingComponents:
    penalty: Decimal
    interest: Decimal
    principal: Decimal

    @property
    def total(self):
        return self.penalty + self.interest + self.principal


@dataclass(frozen=True)
class AllocationResult:
    penalty: Decimal
    interest: Decimal
    principal: Decimal
    applied: Decimal
    unused: Decimal
    fully_paid: bool


def outstanding_components(entry):
    """
    Amounts still unpaid on one schedule row, split into penalty, interest
    and principal.

    amount_paid covers penalty + interest + principal, and penalty is paid
    first, so the paid part of interest and principal is whatever remains of
    amount_paid after penalty_paid is removed (interest is filled before
    principal, matching the allocation order).
    """
    penalty_out = _pos(entry.penalty_due - entry.penalty_paid)

    paid_toward_interest_and_principal = _pos(entry.amount_paid - entry.penalty_paid)
    interest_already_paid = min(paid_toward_interest_and_principal, entry.interest_due)
    principal_already_paid = min(
        _pos(paid_toward_interest_and_principal - interest_already_paid),
        entry.principal_due,
    )

    interest_out = _pos(entry.interest_due - interest_already_paid)
    principal_out = _pos(entry.principal_due - principal_already_paid)
    return OutstandingComponents(penalty_out, interest_out, principal_out)


def allocate_to_entry(entry, amount, pay_date=None, penalty_first=True):
    """
    Apply up to `amount` to one schedule row, mutating the row's
    penalty_paid, amount_paid, status and paid_date. The caller saves the row.

    Order: penalty, interest, principal when `penalty_first` (tenant setting
    penalty_paid_first, default True); otherwise interest, principal, penalty.

    Returns an AllocationResult; `unused` is the part of `amount` the row
    could not absorb, which the caller carries on to the next row.
    """
    owed = outstanding_components(entry)
    remaining = _pos(amount)

    if penalty_first:
        penalty = min(remaining, owed.penalty)
        remaining -= penalty
        interest = min(remaining, owed.interest)
        remaining -= interest
    else:
        interest = min(remaining, owed.interest)
        remaining -= interest
        penalty = min(remaining, owed.penalty)
        remaining -= penalty
    principal = min(remaining, owed.principal)
    remaining -= principal

    applied = penalty + interest + principal
    entry.penalty_paid += penalty
    entry.amount_paid += applied

    fully_paid = applied == owed.total
    if fully_paid:
        entry.status = "PAID"  # LoanSchedule.Status.PAID
        entry.paid_date = pay_date
    else:
        entry.status = "PARTIAL"  # LoanSchedule.Status.PARTIAL

    return AllocationResult(
        penalty=penalty,
        interest=interest,
        principal=principal,
        applied=applied,
        unused=remaining,
        fully_paid=fully_paid,
    )
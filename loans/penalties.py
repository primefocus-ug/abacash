"""
loans/penalties.py
==================
Late-payment penalty assessment shared by the payment flow, the loan detail
view and the daily Celery task, so all of them apply exactly the same rules.

Two modes
---------
1. Rules mode: the loan (its own selection) or the company (default selection)
   has active rules from the tenant's Penalty Rule library. Selected rules add
   together; a CAP_PERCENT rule limits the total penalty on an installment.
2. Legacy mode: no rules selected. The loan's penalty_rate_monthly and
   penalty_frequency apply exactly as before, so existing tenants see no change.

Tenant settings that affect both modes
--------------------------------------
- penalty_period_days: length of a MONTHLY/recurring period (default 30).
- penalty_forgive_when_disabled: when penalties are off, advance the period
  counter so turning them back on does not back-charge (default True).
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Loan, LoanSchedule, PenaltyCharge
from .utils import _round, calculate_penalty, penalty_periods_elapsed

ZERO = Decimal("0")
OPEN_SCHEDULE_STATUSES = ("PENDING", "OVERDUE", "PARTIAL")
PENALTY_ELIGIBLE_LOAN_STATUSES = ("ACTIVE", "RESTRUCTURED")

RULE_ONE_TIME_PERCENT = "ONE_TIME_PERCENT"
RULE_ONE_TIME_FLAT = "ONE_TIME_FLAT"
RULE_RECURRING = "RECURRING"
RULE_CAP_PERCENT = "CAP_PERCENT"
ONE_TIME_RULE_TYPES = (RULE_ONE_TIME_PERCENT, RULE_ONE_TIME_FLAT)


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


# ------------------------------------------------------------------ #
# Settings helpers                                                   #
# ------------------------------------------------------------------ #

def _period_days(company_settings):
    return getattr(company_settings, "penalty_period_days", None) or 30


def _forgive_when_disabled(company_settings):
    return getattr(company_settings, "penalty_forgive_when_disabled", True)


def _penalties_on(loan, company_settings):
    return bool(company_settings.penalties_enabled and loan.penalty_enabled)


def _active_only(items):
    if items is None:
        return []
    return [rule for rule in items.all() if getattr(rule, "is_active", True)]


def effective_penalty_rules(loan, company_settings):
    """
    Rules that apply to this loan, in a stable order. A loan's own selection
    replaces the company default; if the loan has none, the company default
    applies. Returns [] when neither is set (legacy mode).
    """
    try:
        loan_rules = _active_only(getattr(loan, "penalty_rules", None))
    except ValueError:
        # Unsaved Loan instance: M2M cannot be read yet.
        loan_rules = []
    rules = loan_rules or _active_only(getattr(company_settings, "default_penalty_rules", None))
    return sorted(rules, key=lambda r: (getattr(r, "sort_order", 0), getattr(r, "name", "")))


def _loan_can_accrue_penalty(loan, rules=None):
    """
    Loan-level conditions that must hold before any period is marked as
    processed. In legacy mode a 0% rate means nothing can ever be charged, so
    marking periods would only lose them. With rules selected the rate is
    irrelevant, so a 0% rate is allowed.
    """
    if loan.status not in PENALTY_ELIGIBLE_LOAN_STATUSES:
        return False
    if rules:
        return True
    return loan.penalty_rate_monthly > ZERO


# ------------------------------------------------------------------ #
# Installment helpers                                                #
# ------------------------------------------------------------------ #

def _days_overdue(entry, as_of, company_settings):
    return max((as_of - entry.due_date).days - company_settings.grace_period_days, 0)


def _unpaid_installment(entry):
    """Installment amount still owed, excluding penalties already paid."""
    paid_toward_installment = max(entry.amount_paid - entry.penalty_paid, ZERO)
    return max(entry.total_payment - paid_toward_installment, ZERO)


def _rule_key(rule):
    pk = getattr(rule, "pk", None)
    return pk if pk is not None else id(rule)


def _one_time_recorded(entry, rule):
    """True if this one-time rule has already been applied to this installment."""
    if _rule_key(rule) in getattr(entry, "_one_time_keys", set()):
        return True
    if entry.pk is not None and getattr(rule, "pk", None) is not None:
        return PenaltyCharge.objects.filter(schedule=entry, rule_id=rule.pk).exists()
    return False


def _record_charge(entry, rule, rule_type, amount, periods, as_of):
    """Write a ledger row and remember one-time rules for this installment."""
    if rule_type in ONE_TIME_RULE_TYPES:
        if not hasattr(entry, "_one_time_keys"):
            entry._one_time_keys = set()
        entry._one_time_keys.add(_rule_key(rule))
    if entry.pk is not None:
        PenaltyCharge.objects.create(
            schedule=entry,
            rule=rule if getattr(rule, "pk", None) is not None else None,
            rule_type=rule_type,
            amount=amount,
            periods=periods,
            charged_on=as_of,
        )


# ------------------------------------------------------------------ #
# Legacy mode (no rules selected) - unchanged behaviour              #
# ------------------------------------------------------------------ #

def _assess_legacy(entry, loan, as_of, company_settings):
    days_overdue = _days_overdue(entry, as_of, company_settings)
    period_days = _period_days(company_settings)
    periods_overdue = penalty_periods_elapsed(days_overdue, loan.penalty_frequency, period_days)
    previous_periods = entry.penalty_periods_processed
    if periods_overdue <= previous_periods:
        return ZERO

    if not _penalties_on(loan, company_settings):
        # Advance the counter so turning penalties back on never back-charges.
        if _forgive_when_disabled(company_settings):
            entry.penalty_periods_processed = periods_overdue
        return ZERO

    entry.penalty_periods_processed = periods_overdue
    newly_accrued = calculate_penalty(
        _unpaid_installment(entry),
        loan.penalty_rate_monthly,
        days_overdue,
        loan.penalty_frequency,
        periods_already_assessed=previous_periods,
        period_days=period_days,
    )
    entry.penalty_due += newly_accrued
    return newly_accrued


# ------------------------------------------------------------------ #
# Rules mode                                                         #
# ------------------------------------------------------------------ #

def _apply_cap(items, entry, rules):
    """
    Scale the proposed charges down so the installment's total penalty does
    not exceed the lowest CAP_PERCENT rule (as % of the installment amount).
    Returns the (rule, amount, periods) list after capping.
    """
    cap_rules = [r for r in rules if r.rule_type == RULE_CAP_PERCENT]
    if not cap_rules:
        return items
    cap_amount = min(
        _round(entry.total_payment * Decimal(r.value) / Decimal("100")) for r in cap_rules
    )
    room = max(cap_amount - entry.penalty_due, ZERO)
    total = sum((amount for _, amount, _ in items), ZERO)
    if total <= room:
        return items
    if room <= ZERO or total <= ZERO:
        return [(rule, ZERO, periods) for rule, _, periods in items]

    factor = room / total
    scaled = [(rule, _round(amount * factor), periods) for rule, amount, periods in items]
    # Push any rounding difference onto the last charge so the total equals the room.
    residual = room - sum((amount for _, amount, _ in scaled), ZERO)
    rule, amount, periods = scaled[-1]
    scaled[-1] = (rule, amount + residual, periods)
    return scaled


def _assess_rules(entry, loan, as_of, company_settings, rules):
    days_overdue = _days_overdue(entry, as_of, company_settings)
    if days_overdue <= 0:
        return ZERO

    period_days = _period_days(company_settings)
    # Use the loan's own frequency (DAILY or MONTHLY), same as legacy mode, so
    # recurring rules charge per day or per month as configured.
    frequency = getattr(loan, "penalty_frequency", None) or "MONTHLY"
    periods_overdue = penalty_periods_elapsed(days_overdue, frequency, period_days)
    previous_periods = entry.penalty_periods_processed
    has_recurring = any(r.rule_type == RULE_RECURRING for r in rules)
    recurring_due = has_recurring and periods_overdue > previous_periods

    if not _penalties_on(loan, company_settings):
        if _forgive_when_disabled(company_settings):
            # Forgive whatever would have accrued while penalties were off.
            if recurring_due:
                entry.penalty_periods_processed = periods_overdue
            for rule in rules:
                if rule.rule_type in ONE_TIME_RULE_TYPES and not _one_time_recorded(entry, rule):
                    _record_charge(entry, rule, rule.rule_type, ZERO, 0, as_of)
        return ZERO

    unpaid = _unpaid_installment(entry)
    items = []  # (rule, amount, periods)
    for rule in rules:
        value = Decimal(rule.value)
        if rule.rule_type == RULE_ONE_TIME_PERCENT:
            if not _one_time_recorded(entry, rule):
                items.append((rule, _round(unpaid * value / Decimal("100")), 0))
        elif rule.rule_type == RULE_ONE_TIME_FLAT:
            if not _one_time_recorded(entry, rule):
                items.append((rule, _round(value), 0))
        elif rule.rule_type == RULE_RECURRING:
            new_periods = periods_overdue - previous_periods
            if new_periods > 0:
                amount = _round(unpaid * value / Decimal("100") * Decimal(new_periods))
                items.append((rule, amount, new_periods))

    if recurring_due:
        # Periods are marked even when a cap truncates the charge, so they are
        # never charged twice.
        entry.penalty_periods_processed = periods_overdue

    items = _apply_cap(items, entry, rules)
    added = ZERO
    for rule, amount, periods in items:
        _record_charge(entry, rule, rule.rule_type, amount, periods, as_of)
        added += amount

    entry.penalty_due += added
    return added


def assess_schedule_penalty(entry, loan, as_of, company_settings, rules=None):
    """
    Accrue penalty on one schedule row up to `as_of`. Mutates
    entry.penalty_due and entry.penalty_periods_processed; the caller saves
    the entry. Returns the newly accrued amount.

    `rules` may be passed by callers that already resolved them for a batch;
    otherwise they are resolved here. Used by the payment flow and by
    accrue_overdue_penalties, so both apply the same rules.
    """
    if rules is None:
        rules = effective_penalty_rules(loan, company_settings)
    if not _loan_can_accrue_penalty(loan, rules):
        return ZERO
    if rules:
        return _assess_rules(entry, loan, as_of, company_settings, rules)
    return _assess_legacy(entry, loan, as_of, company_settings)


def accrue_overdue_penalties(loan, company_settings, as_of=None):
    """
    Bring a loan's overdue installments up to date as of `as_of` (today by
    default). Only rows whose due date has passed are touched, so this is
    a no-op for loans with nothing overdue. Returns the total penalty newly
    added to the loan, and updates loan.outstanding_balance to match.
    """
    as_of = as_of or timezone.localdate()
    total = ZERO
    with transaction.atomic():
        locked_loan = Loan.objects.select_for_update().get(pk=loan.pk)
        rules = effective_penalty_rules(locked_loan, company_settings)
        if not _loan_can_accrue_penalty(locked_loan, rules):
            return ZERO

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
            old_due = entry.penalty_due
            total += assess_schedule_penalty(
                entry, locked_loan, as_of, company_settings, rules=rules,
            )
            if entry.penalty_periods_processed != old_periods or entry.penalty_due != old_due:
                entry.save(update_fields=["penalty_due", "penalty_periods_processed"])

        if total:
            locked_loan.outstanding_balance += total
            locked_loan.save(update_fields=["outstanding_balance", "updated_at"])

    loan.outstanding_balance = locked_loan.outstanding_balance
    return total
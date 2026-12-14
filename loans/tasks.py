"""
loans/tasks.py
==============
Automated daily accrual of late-payment penalties for every tenant.

Penalties used to accrue only when a loan was opened or a payment was
recorded, so reminders and reports could show stale amounts. This task
brings every overdue installment up to date once a day.

Schedule: CELERY_BEAT_SCHEDULE in config/settings.py (06:00 Africa/Kampala),
so penalties are current before reminders go out at 08:00.

Manual run (one tenant, or all):
    python manage.py accrue_penalties --schema=<schema>
    python manage.py accrue_penalties --all-tenants
    python manage.py accrue_penalties --all-tenants --as-of=2026-12-01
"""

import logging
from datetime import date
from decimal import Decimal

from celery import shared_task
from django.utils import timezone
from django_tenants.utils import get_tenant_model, tenant_context

logger = logging.getLogger("loans.penalties")


def accrue_penalties_for_current_tenant(as_of=None):
    """
    Accrue penalties for every eligible loan in the active tenant schema.
    Must run inside tenant_context / schema_context. Each loan is handled
    independently, so one bad loan does not stop the others.
    """
    from accounts.models import CompanySettings
    from loans.models import Loan, LoanSchedule
    from loans.penalties import (
        OPEN_SCHEDULE_STATUSES,
        PENALTY_ELIGIBLE_LOAN_STATUSES,
        accrue_overdue_penalties,
    )

    company_settings = CompanySettings.get()
    if not company_settings.penalties_enabled:
        return {"skipped": "penalties_enabled is off in CompanySettings"}

    as_of = as_of or timezone.localdate()

    loan_ids = list(
        LoanSchedule.objects.filter(
            status__in=OPEN_SCHEDULE_STATUSES,
            due_date__lt=as_of,
            loan__status__in=PENALTY_ELIGIBLE_LOAN_STATUSES,
            loan__penalty_enabled=True,
            loan__penalty_rate_monthly__gt=0,
        )
        .order_by()
        .values_list("loan_id", flat=True)
        .distinct()
    )

    loans_charged = 0
    total_added = Decimal("0")
    errors = {}
    for loan in Loan.objects.filter(pk__in=loan_ids).order_by("pk"):
        try:
            added = accrue_overdue_penalties(loan, company_settings, as_of=as_of)
        except Exception as exc:  # keep going for the other loans
            logger.exception("Penalty accrual failed for loan %s", loan.loan_number)
            errors[loan.loan_number] = str(exc)
            continue
        if added:
            loans_charged += 1
            total_added += added

    return {
        "as_of": as_of.isoformat(),
        "loans_checked": len(loan_ids),
        "loans_charged": loans_charged,
        "total_added": str(total_added),
        "errors": errors,
    }


@shared_task(name="loans.accrue_overdue_penalties", max_retries=1)
def accrue_overdue_penalties_all_tenants(as_of_iso=None):
    """
    Daily task: bring overdue penalties up to date for every tenant.
    Celery runs outside the request cycle, so each tenant's schema is set
    explicitly with tenant_context (same approach as reminders.check_due_payments).
    """
    as_of = date.fromisoformat(as_of_iso) if as_of_iso else None
    results = {}
    for tenant in get_tenant_model().objects.exclude(schema_name="public"):
        try:
            with tenant_context(tenant):
                results[tenant.schema_name] = accrue_penalties_for_current_tenant(as_of)
        except Exception as exc:
            logger.exception("Penalty accrual failed for tenant %s", tenant.schema_name)
            results[tenant.schema_name] = {"error": str(exc)}
    return results
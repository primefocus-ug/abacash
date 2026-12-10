"""
Test the view-time penalty accrual on a real loan in a tenant.

Picks an ACTIVE loan (penalties on), backdates its unpaid installments so they
are overdue, then runs accrue_overdue_penalties twice and reports:
  - penalty added on the first run (should be > 0)
  - penalty added on the second run (should be 0, no double charge)

By default everything is rolled back, so no data changes. Add --commit to keep
the backdated due dates and penalties.

    python manage.py test_penalty --schema=<schema>
    python manage.py test_penalty --schema=<schema> --loan=LN-2026-00005
    python manage.py test_penalty --schema=<schema> --days-overdue 60
    python manage.py test_penalty --schema=<schema> --commit
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import CompanySettings
from loans.models import Loan, LoanSchedule
from loans.penalties import accrue_overdue_penalties
from tenants.command_utils import TenantSchemaCommand


class Command(TenantSchemaCommand):
    help = "Backdate a loan's unpaid installments and verify view-time penalty accrual."

    def add_tenant_arguments(self, parser):
        parser.add_argument("--loan", default=None, help="Loan number to test (default: first eligible ACTIVE loan).")
        parser.add_argument("--days-overdue", type=int, default=45, help="How far back to set the unpaid due dates.")
        parser.add_argument("--commit", action="store_true", help="Keep the changes instead of rolling back.")

    def handle_tenant(self, schema, *args, **opts):
        settings_obj = CompanySettings.get()
        self.stdout.write(f"Schema: {schema}")
        self.stdout.write(
            f"Company penalties_enabled={settings_obj.penalties_enabled}, "
            f"grace_period_days={settings_obj.grace_period_days}"
        )
        if not settings_obj.penalties_enabled:
            self.stdout.write(self.style.ERROR("Penalties are OFF in company settings. Turn them on first."))
            return

        qs = Loan.objects.filter(status__in=["ACTIVE", "RESTRUCTURED"], penalty_enabled=True)
        if opts["loan"]:
            qs = qs.filter(loan_number=opts["loan"])
        else:
            qs = qs.filter(penalty_rate_monthly__gt=0)
        loan = qs.order_by("loan_number").first()
        if loan is None:
            self.stdout.write(self.style.ERROR(
                "No ACTIVE loan with penalties enabled and a rate above 0% found. "
                "Run fix_penalty_rates, or create and approve a loan first."
            ))
            return
        if loan.penalty_rate_monthly <= 0:
            self.stdout.write(self.style.ERROR(
                f"{loan.loan_number} has a 0% penalty rate, so it can never accrue a penalty."
            ))
            return

        as_of = timezone.localdate()
        backdate = as_of - timedelta(days=opts["days_overdue"])
        mode = "COMMIT" if opts["commit"] else "ROLLBACK (no data kept)"
        self.stdout.write(f"Loan {loan.loan_number} [{loan.status}] freq={loan.penalty_frequency} "
                          f"rate={loan.penalty_rate_monthly}% — mode: {mode}")

        try:
            with transaction.atomic():
                pending = LoanSchedule.objects.filter(
                    loan=loan, status__in=["PENDING", "OVERDUE", "PARTIAL"]
                ).order_by("period_number")
                count = pending.count()
                if count == 0:
                    self.stdout.write(self.style.ERROR("This loan has no unpaid installments to test."))
                    raise _Rollback
                # Reset prior accrual so the result doesn't depend on earlier runs.
                pending.update(due_date=backdate, penalty_periods_processed=0)
                self.stdout.write(f"Backdated {count} unpaid installment(s) to due date {backdate}.")

                loan.refresh_from_db()
                before = loan.outstanding_balance
                first = accrue_overdue_penalties(loan, settings_obj, as_of=as_of)
                loan.refresh_from_db()
                after_first = loan.outstanding_balance

                second = accrue_overdue_penalties(loan, settings_obj, as_of=as_of)
                loan.refresh_from_db()
                after_second = loan.outstanding_balance

                self.stdout.write(f"Outstanding before:        {before:,.2f}")
                self.stdout.write(f"First view added penalty:  {first:,.2f}  -> outstanding {after_first:,.2f}")
                self.stdout.write(f"Second view added penalty: {second:,.2f}  -> outstanding {after_second:,.2f}")

                for row in LoanSchedule.objects.filter(loan=loan, due_date=backdate).order_by("period_number"):
                    self.stdout.write(
                        f"  period {row.period_number}: penalty_due={row.penalty_due:,.2f} "
                        f"periods_processed={row.penalty_periods_processed}"
                    )

                if first > Decimal("0") and second == Decimal("0"):
                    self.stdout.write(self.style.SUCCESS("PASS: penalty applied once and not double-charged."))
                elif first == Decimal("0"):
                    self.stdout.write(self.style.ERROR(
                        "FAIL: no penalty added. Check grace_period_days vs days-overdue, and loan/company penalty flags."
                    ))
                else:
                    self.stdout.write(self.style.ERROR("FAIL: penalty was added again on the second run."))

                if not opts["commit"]:
                    raise _Rollback
        except _Rollback:
            self.stdout.write("Rolled back. No data changed.")
        else:
            self.stdout.write("Committed.")


class _Rollback(Exception):
    pass
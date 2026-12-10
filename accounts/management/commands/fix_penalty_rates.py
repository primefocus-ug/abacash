"""
Repair loans that have penalties enabled but a 0% penalty rate.

Such loans were created from a product whose penalty rate was 0, so they
could never accrue a penalty. This sets their rate to the company's
default_penalty_rate. Overdue periods already marked as processed stay
uncharged unless you pass --charge-past-periods, which clears
penalty_periods_processed so the next accrual charges them retroactively.

Dry run by default:
    python manage.py fix_penalty_rates --schema=aba
    python manage.py fix_penalty_rates --schema=aba --apply
    python manage.py fix_penalty_rates --schema=aba --apply --charge-past-periods
    python manage.py fix_penalty_rates --all-tenants --apply
"""
from decimal import Decimal

from django.db import transaction

from accounts.models import CompanySettings
from loans.models import Loan, LoanSchedule
from loans.penalties import OPEN_SCHEDULE_STATUSES
from tenants.command_utils import TenantSchemaCommand


class Command(TenantSchemaCommand):
    help = "Give penalty-enabled loans with a 0% rate the company default rate."

    def add_tenant_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Save changes (default: dry run).")
        parser.add_argument(
            "--charge-past-periods", action="store_true",
            help="Also charge overdue periods that passed while the rate was 0%%.",
        )

    def handle_tenant(self, schema, *args, **opts):
        settings_obj = CompanySettings.get()
        rate = settings_obj.default_penalty_rate or Decimal("0")
        if rate <= 0:
            self.stdout.write(self.style.ERROR(
                f"[{schema}] default_penalty_rate is 0. Set it in company settings first."
            ))
            return

        loans = Loan.objects.filter(
            penalty_enabled=True,
            penalty_rate_monthly__lte=0,
            status__in=["ACTIVE", "RESTRUCTURED", "APPROVED", "DRAFT", "PENDING"],
        ).order_by("loan_number")

        count = loans.count()
        self.stdout.write(f"[{schema}] {count} loan(s) with penalties on but a 0% rate -> {rate}%")
        for loan in loans:
            self.stdout.write(f"  {loan.loan_number} [{loan.status}]")
        if not count or not opts["apply"]:
            if count:
                self.stdout.write("Dry run. Re-run with --apply to save.")
            return

        with transaction.atomic():
            ids = list(loans.values_list("id", flat=True))
            if opts["charge_past_periods"]:
                LoanSchedule.objects.filter(
                    loan_id__in=ids, status__in=OPEN_SCHEDULE_STATUSES
                ).update(penalty_periods_processed=0)
            Loan.objects.filter(id__in=ids).update(penalty_rate_monthly=rate)
        self.stdout.write(self.style.SUCCESS(f"[{schema}] Updated {count} loan(s)."))

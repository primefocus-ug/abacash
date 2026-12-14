"""
Accrue late-payment penalties for overdue installments.

Same work as the daily Celery task loans.accrue_overdue_penalties, runnable
by hand or from cron. Safe to run repeatedly: each overdue period is charged
once.

    python manage.py accrue_penalties --schema=aba
    python manage.py accrue_penalties --all-tenants
    python manage.py accrue_penalties --all-tenants --as-of=2026-12-01
"""
from datetime import date

from django.core.management.base import CommandError

from loans.tasks import accrue_penalties_for_current_tenant
from tenants.command_utils import TenantSchemaCommand


class Command(TenantSchemaCommand):
    help = "Accrue overdue late-payment penalties for one tenant or all tenants."

    def add_tenant_arguments(self, parser):
        parser.add_argument(
            "--as-of",
            dest="as_of",
            default=None,
            help="Accrue as of this date (YYYY-MM-DD). Defaults to today.",
        )

    def handle_tenant(self, schema, *args, **opts):
        as_of = None
        if opts.get("as_of"):
            try:
                as_of = date.fromisoformat(opts["as_of"])
            except ValueError as exc:
                raise CommandError("--as-of must be YYYY-MM-DD.") from exc

        result = accrue_penalties_for_current_tenant(as_of)
        if "skipped" in result:
            self.stdout.write(self.style.WARNING(f"[{schema}] {result['skipped']}"))
            return

        self.stdout.write(
            f"[{schema}] as of {result['as_of']}: checked {result['loans_checked']} loan(s), "
            f"charged {result['loans_charged']}, added {result['total_added']}"
        )
        for loan_number, message in result["errors"].items():
            self.stderr.write(self.style.ERROR(f"[{schema}] {loan_number}: {message}"))
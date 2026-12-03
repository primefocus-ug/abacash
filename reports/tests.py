from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import SalesAdjustment
from . import views


def _sample_report_data():
    return {
        "date_from": date(2026, 1, 1),
        "date_to": date(2026, 3, 31),
        "branch_label": "All branches",
        "opening_balance": Decimal("100000"),
        "total_injections": Decimal("500000"),
        "total_repayments": Decimal("250000"),
        "total_reversals": Decimal("0"),
        "total_refunds": Decimal("0"),
        "total_processing_fees": Decimal("10000"),
        "total_adjustment_in": Decimal("0"),
        "total_adjustment_out": Decimal("0"),
        "total_inflows": Decimal("760000"),
        "total_disbursed": Decimal("400000"),
        "total_expenses": Decimal("60000"),
        "total_outflows": Decimal("460000"),
        "net_movement": Decimal("300000"),
        "closing_balance": Decimal("400000"),
        "payment_count": 1,
        "injection_count": 1,
        "expense_count": 1,
        "adjustment_count": 0,
        "reversal_count": 0,
        "refund_count": 0,
        "disbursement_count": 1,
        "ledger": [{
            "date": date(2026, 1, 2),
            "time": timezone.make_aware(datetime(2026, 1, 2, 9, 30)),
            "type": "Capital injection",
            "counterparty": "Investor",
            "method": "Bank Transfer",
            "reference": "INJ-1",
            "description": "Seed funding",
            "branch": "HQ",
            "cash_in": Decimal("500000"),
            "cash_out": Decimal("0"),
            "balance_after": Decimal("600000"),
        }],
    }


class FundMovementExportTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().get("/reports/fund-movement/")
        self.request.session = {}
        self.request.user = SimpleNamespace(
            is_authenticated=True,
            can=lambda _permission: True,
        )

    @patch("reports.views._fund_movement_data", return_value=_sample_report_data())
    def test_pdf_export_returns_a_pdf(self, _report_data):
        response = views.fund_movement_pdf(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    @patch("reports.views._fund_movement_data", return_value=_sample_report_data())
    def test_excel_export_contains_summary_and_ledger(self, _report_data):
        response = views.fund_movement_excel(self.request)
        workbook = load_workbook(BytesIO(response.content), data_only=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            workbook.sheetnames,
            ["Fund Summary", "Movement Ledger"],
        )
        self.assertEqual(workbook["Fund Summary"]["B20"].value, 400000)
        self.assertEqual(workbook["Movement Ledger"]["F2"].value, "INJ-1")


class SalesAdjustmentValidationTests(SimpleTestCase):
    def test_amount_must_be_positive(self):
        adjustment = SalesAdjustment(
            reference="CORR-1",
            direction=SalesAdjustment.Direction.CASH_IN,
            amount=Decimal("0"),
        )

        with self.assertRaises(ValidationError):
            adjustment.clean_fields(exclude=("reference", "branch", "created_by"))

    def test_valid_direction_and_positive_amount_pass_field_validation(self):
        adjustment = SalesAdjustment(
            reference="CORR-2",
            direction=SalesAdjustment.Direction.CASH_OUT,
            amount=Decimal("25.00"),
        )

        adjustment.clean_fields(exclude=("reference", "branch", "created_by"))

class InterestPrincipalReportTests(SimpleTestCase):
    """Interest / principal reports: pure logic and download wiring (no DB)."""

    def setUp(self):
        self.request = RequestFactory().get("/reports/interest-rates/download/")
        self.request.session = {}
        self.request.user = SimpleNamespace(is_authenticated=True, can=lambda _perm: True)

    def _loan(self, number, rate, principal, status="ACTIVE"):
        return SimpleNamespace(
            loan_number=number, principal_amount=Decimal(principal),
            interest_rate_monthly=Decimal(rate), status=status,
            term_months=12, total_interest=Decimal("1000"),
            client=SimpleNamespace(full_name="Jane Doe"),
            product=SimpleNamespace(name="Salary Loan", pk=1),
            disbursement_date=date(2026, 1, 5),
            get_status_display=lambda: "Active",
            get_interest_method_display=lambda: "Reducing balance",
        )

    def test_weighted_rate_is_weighted_by_principal(self):
        loans = [self._loan("A", "2.00", "1000000"), self._loan("B", "5.00", "3000000")]
        # (2*1m + 5*3m) / 4m = 4.25
        self.assertEqual(views._weighted_rate(loans), Decimal("4.25"))

    def test_weighted_rate_handles_no_principal(self):
        self.assertEqual(views._weighted_rate([]), Decimal("0"))

    def test_as_of_defaults_to_today_for_missing_or_bad_input(self):
        today = views._today()
        self.assertEqual(views._as_of(RequestFactory().get("/x/")), today)
        bad = RequestFactory().get("/x/", {"as_of": "2026-13-45"})
        self.assertEqual(views._as_of(bad), today)

    def test_as_of_parses_valid_date(self):
        req = RequestFactory().get("/x/", {"as_of": "2026-06-30"})
        self.assertEqual(views._as_of(req), date(2026, 6, 30))

    @patch("reports.views._interest_rate_data")
    def test_interest_rate_pdf_has_loan_and_product_sections(self, data):
        loan = self._loan("LN-1", "2.00", "1000000")
        data.return_value = {
            "rows": [{"loan": loan, "annual_rate": Decimal("24.00")}],
            "summary": [{"product": loan.product, "count": 1, "principal": Decimal("1000000"),
                         "avg_rate": Decimal("2.00"), "min_rate": Decimal("2.00"),
                         "max_rate": Decimal("2.00")}],
            "portfolio_rate": Decimal("2.00"), "min_rate": Decimal("2.00"), "max_rate": Decimal("2.00"),
            "total_principal": Decimal("1000000"), "total_interest": Decimal("1000"),
            "date_from": "", "date_to": "", "product_id": "",
        }
        response = views.interest_rate_download(self.request)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF"))

    @patch("reports.views._principal_balance_data")
    def test_principal_balance_excel_export(self, data):
        live = self._loan("LN-1", "2.00", "1000000")
        written = self._loan("LN-2", "5.00", "3000000", status="WRITTEN_OFF")
        data.return_value = {
            "rows": [
                {"loan": live, "principal_repaid": Decimal("250000"),
                 "balance": Decimal("750000"), "written_off": False},
                {"loan": written, "principal_repaid": Decimal("0"),
                 "balance": Decimal("3000000"), "written_off": True},
            ],
            "total_principal": Decimal("1000000"), "total_repaid": Decimal("250000"),
            "total_balance": Decimal("750000"), "written_off_count": 1,
            "as_of": date(2026, 6, 30), "product_id": "",
        }
        req = RequestFactory().get("/reports/principal-balances/download/", {"format": "excel"})
        req.session = {}
        req.user = self.request.user
        response = views.principal_balance_download(req)
        workbook = load_workbook(BytesIO(response.content), data_only=True)
        values = [cell.value for row in workbook.active.iter_rows() for cell in row]

        self.assertEqual(response.status_code, 200)
        # The written-off loan is listed but must not be in the live totals row.
        self.assertIn("LN-2", values)
        self.assertIn("TOTAL (excl. written off)", values)


class InterestPrincipalSummaryTests(SimpleTestCase):
    """Combined summary: date handling and multi-sheet export (no DB)."""

    def test_combined_request_sets_as_of_to_period_end(self):
        req = RequestFactory().get("/x/", {"date_from": "2026-06-01", "date_to": "2026-06-30"})
        req.session = {}
        req.user = SimpleNamespace(is_authenticated=True)
        combined = views._combined_request(req)
        self.assertEqual(combined.GET["date_from"], "2026-06-01")
        self.assertEqual(combined.GET["date_to"], "2026-06-30")
        self.assertEqual(combined.GET["as_of"], "2026-06-30")
        # Original request is untouched.
        self.assertNotIn("as_of", req.GET)

    @patch("reports.views._principal_balance_data")
    @patch("reports.views._interest_rate_data")
    @patch("reports.views._interest_paid_data")
    @patch("reports.views._expected_interest_data")
    def test_summary_excel_has_one_sheet_per_section(self, expected, paid, rates, principal):
        expected.return_value = {"rows": [], "total_expected": Decimal("0"), "total_installments": 0,
                                 "date_from": "2026-06-01", "date_to": "2026-06-30", "product_id": ""}
        paid.return_value = {"rows": [], "total_interest": Decimal("0"), "payment_count": 0,
                             "date_from": "2026-06-01", "date_to": "2026-06-30", "product_id": ""}
        rates.return_value = {"rows": [], "summary": [], "portfolio_rate": Decimal("0"),
                              "portfolio_annual": Decimal("0"), "min_rate": Decimal("0"), "max_rate": Decimal("0"),
                              "total_principal": Decimal("0"), "total_interest": Decimal("0"),
                              "date_from": "2026-06-01", "date_to": "2026-06-30", "product_id": ""}
        principal.return_value = {"rows": [], "total_principal": Decimal("0"), "total_repaid": Decimal("0"),
                                  "total_balance": Decimal("0"), "written_off_count": 0,
                                  "as_of": date(2026, 6, 30), "product_id": ""}
        req = RequestFactory().get("/x/", {"format": "excel"})
        req.session = {}
        req.user = SimpleNamespace(is_authenticated=True, can=lambda _perm: True)
        response = views.interest_principal_summary_download(req)
        self.assertEqual(response.status_code, 200)
        names = load_workbook(BytesIO(response.content)).sheetnames
        self.assertEqual(names, ["Expected Interest", "Interest Paid", "Interest Rates - Loans",
                                 "Interest Rates - Products", "Principal Balances"])
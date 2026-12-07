import queue
import tempfile
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from accounting import AccountingBook, AccountingError, VoucherLine
from app import (
    HesabinoApp,
    format_numeric_input,
    fit_window_dimensions,
    gregorian_to_jalali,
    jalali_month_calendar,
    parse_amount,
    parse_signed_amount,
    persian_digits,
    responsive_button_columns,
    responsive_layout_state,
    scrollbar_needed,
    is_trusted_source_url,
)
from calculations import (
    break_even_units,
    payroll_calculation,
    straight_line_depreciation,
    vat_calculation,
    payroll_calculation_1405,
    progressive_income_tax,
)
from decimal import Decimal


class AccountingBookTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.book = AccountingBook(Path(self.temp_dir.name) / "test.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_received_check_register_settle_and_return(self):
        customer_id = self.book.add_party("customer", "مشتری چک")
        check_id = self.book.register_check(
            "received",
            customer_id,
            "CH-100",
            "1405/02/10",
            250_000,
            "بانک ملی",
        )

        check = self.book.checks()[0]
        self.assertEqual(check["status"], "pending")
        self.assertEqual(check["amount"], 250_000)

        self.book.settle_check(check_id, "1405/02/10")
        check = self.book.checks()[0]
        self.assertEqual(check["status"], "paid")

        self.book.return_check(check_id, "1405/02/11")
        check = self.book.checks()[0]
        self.assertEqual(check["status"], "returned")

    def test_issued_check_register_and_cancel(self):
        supplier_id = self.book.add_party("supplier", "فروشنده چک")
        check_id = self.book.register_check(
            "issued",
            supplier_id,
            "CH-200",
            "1405/03/10",
            175_000,
            "بانک ملت",
        )
        self.book.cancel_check(check_id)
        check = self.book.checks()[0]
        self.assertEqual(check["status"], "cancelled")
        self.assertIsNone(check["registration_voucher_id"])

    def test_invoice_check_payment_links_received_and_issued_checks(self):
        customer_id = self.book.add_party("customer", "مشتری نسیه و چک")
        product_id = self.book.add_product(
            "CHECK-SALE", "کالای چکی", sale_price=300_000, initial_stock=2
        )
        sale_id = self.book.create_invoice(
            "sale", "1405/03/01", customer_id,
            [(product_id, 1, 300_000)],
        )
        self.book.post_invoice(sale_id)
        payment_id = self.book.record_invoice_check_payment(
            sale_id,
            "1405/03/01",
            300_000,
            "SALE-CHECK-1",
            "1405/04/01",
            "1002",
            "بانک ملی",
        )
        check = self.book.checks()[0]
        self.assertEqual(check["invoice_id"], sale_id)
        self.assertEqual(check["direction"], "received")
        self.assertEqual(check["amount"], 300_000)
        self.assertGreater(payment_id, 0)

        supplier_id = self.book.add_party("supplier", "فروشنده چک خرید")
        purchase_product_id = self.book.add_product(
            "CHECK-PURCHASE", "کالای خرید چکی",
            purchase_price=200_000,
        )
        purchase_id = self.book.create_invoice(
            "purchase", "1405/03/02", supplier_id,
            [(purchase_product_id, 1, 200_000)],
        )
        self.book.post_invoice(purchase_id)
        self.book.record_invoice_check_payment(
            purchase_id,
            "1405/03/02",
            200_000,
            "PURCHASE-CHECK-1",
            "1405/04/02",
            "1002",
            "بانک ملت",
        )
        issued = next(
            check for check in self.book.checks()
            if check["direction"] == "issued"
        )
        self.assertEqual(issued["invoice_id"], purchase_id)

    def test_balanced_voucher_is_saved_and_reflected_in_reports(self):
        voucher_id = self.book.create_voucher(
            "1405/01/15",
            "دریافت وجه بابت فروش",
            [VoucherLine("1001", 1_000_000, 0), VoucherLine("4001", 0, 1_000_000)],
        )

        self.assertEqual(voucher_id, 1)
        summary = self.book.financial_summary()
        self.assertEqual(summary["revenue"], 1_000_000)
        self.assertEqual(summary["assets"], 1_000_000)
        self.assertEqual(summary["equity"], 1_000_000)

    def test_fiscal_year_close_posts_profit_to_retained_earnings_and_locks_dates(self):
        self.book.create_voucher(
            "1405/03/01",
            "فروش دوره",
            [VoucherLine("1001", 1_000, 0), VoucherLine("4001", 0, 1_000)],
        )
        self.book.create_voucher(
            "1405/04/01",
            "هزینه دوره",
            [VoucherLine("6001", 300, 0), VoucherLine("1001", 0, 300)],
        )
        period_id = self.book.create_fiscal_period(
            "۱۴۰۵", "1405/01/01", "1405/12/29"
        )

        closing_voucher_id = self.book.close_fiscal_period(period_id)

        self.assertIsNotNone(closing_voucher_id)
        period = self.book.fiscal_periods()[0]
        self.assertEqual(period["status"], "closed")
        self.assertEqual(period["closing_voucher_id"], closing_voucher_id)
        retained = next(
            row for row in self.book.trial_balance() if row["code"] == "3101"
        )
        self.assertEqual(retained["credit"], 700)
        sales = next(
            row for row in self.book.trial_balance() if row["code"] == "4001"
        )
        self.assertEqual((sales["debit"], sales["credit"]), (0, 0))
        opening = self.book.account_ledger(
            "1001", "1406/01/01", "1406/12/29"
        )
        self.assertEqual(opening["opening_balance"], 700)
        with self.assertRaisesRegex(AccountingError, "بسته"):
            self.book.create_voucher(
                "1405/12/29",
                "ثبت در سال بسته",
                [VoucherLine("1001", 10, 0), VoucherLine("4001", 0, 10)],
            )
        with self.assertRaisesRegex(AccountingError, "بسته"):
            self.book.delete_voucher(1)
        customer_id = self.book.add_party("customer", "مشتری سال بسته")
        product_id = self.book.add_product(
            "CLOSED-PERIOD", "کالای سال بسته", sale_price=10, initial_stock=1
        )
        with self.assertRaisesRegex(AccountingError, "بسته"):
            self.book.create_invoice(
                "sale", "1405/12/29", customer_id, [(product_id, 1, 10)]
            )
        self.assertEqual(self.book.invoices(), [])
        with self.assertRaisesRegex(AccountingError, "بسته"):
            self.book.adjust_stock(product_id, 2, "1405/12/29")
        self.assertEqual(self.book.products()[0]["stock"], 1)

    def test_reopening_fiscal_year_removes_closing_voucher_and_unlocks_dates(self):
        self.book.create_voucher(
            "1405/03/01",
            "فروش دوره",
            [VoucherLine("1001", 1_000, 0), VoucherLine("4001", 0, 1_000)],
        )
        period_id = self.book.create_fiscal_period(
            "۱۴۰۵", "1405/01/01", "1405/12/29"
        )
        closing_voucher_id = self.book.close_fiscal_period(period_id)

        self.book.reopen_fiscal_period(period_id)

        period = self.book.fiscal_periods()[0]
        self.assertEqual(period["status"], "open")
        self.assertIsNone(period["closing_voucher_id"])
        self.assertNotIn(
            closing_voucher_id, [voucher["id"] for voucher in self.book.vouchers()]
        )
        self.book.create_voucher(
            "1405/12/29",
            "اصلاح پس از بازگشایی",
            [VoucherLine("1001", 10, 0), VoucherLine("4001", 0, 10)],
        )

    def test_fiscal_periods_reject_overlaps_and_close_in_order(self):
        older_id = self.book.create_fiscal_period(
            "۱۴۰۴", "1404/01/01", "1404/12/29"
        )
        newer_id = self.book.create_fiscal_period(
            "۱۴۰۵", "1405/01/01", "1405/12/29"
        )
        with self.assertRaisesRegex(AccountingError, "هم‌پوشانی"):
            self.book.create_fiscal_period(
                "دورهٔ هم‌پوشان", "1405/06/01", "1406/05/31"
            )
        with self.assertRaisesRegex(AccountingError, "قدیمی‌تر"):
            self.book.close_fiscal_period(newer_id)
        self.book.close_fiscal_period(older_id)
        self.book.close_fiscal_period(newer_id)
        with self.assertRaisesRegex(AccountingError, "سال مالی بعدی"):
            self.book.reopen_fiscal_period(older_id)

    def test_fiscal_period_cannot_close_with_draft_invoice(self):
        customer_id = self.book.add_party("customer", "مشتری دوره")
        product_id = self.book.add_product(
            "PERIOD-DRAFT", "کالای دوره", sale_price=100, initial_stock=1
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/03/01", customer_id, [(product_id, 1, 100)]
        )
        period_id = self.book.create_fiscal_period(
            "۱۴۰۵", "1405/01/01", "1405/12/29"
        )

        with self.assertRaisesRegex(AccountingError, "پیش‌نویس فاکتور"):
            self.book.close_fiscal_period(period_id)

        self.book.delete_invoice_draft(invoice_id)
        self.book.close_fiscal_period(period_id)

    def test_account_ledger_filters_period_and_carries_natural_opening_balance(self):
        self.book.create_voucher(
            "1404/12/29",
            "ماندهٔ ابتدای دوره",
            [VoucherLine("1001", 1_000, 0), VoucherLine("3001", 0, 1_000)],
        )
        self.book.create_voucher(
            "1405/01/10",
            "واریز",
            [VoucherLine("1001", 300, 0), VoucherLine("4001", 0, 300)],
        )
        self.book.create_voucher(
            "1405/01/12",
            "سرمایه‌گذاری",
            [VoucherLine("1001", 50, 0), VoucherLine("3001", 0, 50)],
        )
        self.book.create_voucher(
            "1405/01/20",
            "برداشت",
            [VoucherLine("6001", 100, 0), VoucherLine("1001", 0, 100)],
        )

        ledger = self.book.account_ledger("1001", "1405/01/01", "1405/01/15")
        credit_ledger = self.book.account_ledger(
            "3001", "1405/01/01", "1405/01/15"
        )

        self.assertEqual(ledger["opening_balance"], 1_000)
        self.assertEqual(ledger["period_debit"], 350)
        self.assertEqual(ledger["period_credit"], 0)
        self.assertEqual(ledger["closing_balance"], 1_350)
        self.assertEqual(len(ledger["entries"]), 2)
        self.assertEqual(ledger["entries"][-1]["balance"], 1_350)
        self.assertEqual(credit_ledger["opening_balance"], 1_000)
        self.assertEqual(credit_ledger["period_credit"], 50)
        self.assertEqual(credit_ledger["closing_balance"], 1_050)

    def test_party_ledgers_show_customer_and_supplier_natural_balances(self):
        customer_id = self.book.add_party("customer", "مشتری دفتر")
        supplier_id = self.book.add_party("supplier", "فروشنده دفتر")
        self.book.create_voucher(
            "1404/12/29",
            "فروش نسیه",
            [
                VoucherLine("1101", 1_000, 0, customer_id),
                VoucherLine("4001", 0, 1_000),
            ],
        )
        self.book.create_voucher(
            "1405/01/10",
            "دریافت از مشتری",
            [
                VoucherLine("1001", 250, 0),
                VoucherLine("1101", 0, 250, customer_id),
            ],
        )
        self.book.create_voucher(
            "1404/12/29",
            "خرید نسیه",
            [
                VoucherLine("5002", 700, 0),
                VoucherLine("2001", 0, 700, supplier_id),
            ],
        )
        self.book.create_voucher(
            "1405/01/11",
            "پرداخت به فروشنده",
            [
                VoucherLine("2001", 200, 0, supplier_id),
                VoucherLine("1001", 0, 200),
            ],
        )

        customer = self.book.party_ledger(
            customer_id, "1405/01/01", "1405/01/31"
        )
        supplier = self.book.party_ledger(
            supplier_id, "1405/01/01", "1405/01/31"
        )

        self.assertEqual(customer["opening_balance"], 1_000)
        self.assertEqual(customer["period_credit"], 250)
        self.assertEqual(customer["closing_balance"], 750)
        self.assertEqual(supplier["opening_balance"], 700)
        self.assertEqual(supplier["period_debit"], 200)
        self.assertEqual(supplier["closing_balance"], 500)

    def test_ledger_reports_reject_invalid_accounts_parties_and_periods(self):
        customer_id = self.book.add_party("customer", "طرف حساب")
        with self.assertRaises(AccountingError):
            self.book.account_ledger("missing", "1405/01/01", "1405/01/31")
        with self.assertRaises(AccountingError):
            self.book.account_ledger("1001", "1405/02/01", "1405/01/31")
        with self.assertRaises(AccountingError):
            self.book.party_ledger(customer_id + 1, "1405/01/01", "1405/01/31")

    def test_unbalanced_voucher_is_rejected_without_partial_save(self):
        with self.assertRaises(AccountingError):
            self.book.create_voucher(
                "1405/01/15",
                "سند نامتوازن",
                [VoucherLine("1001", 1_000, 0), VoucherLine("4001", 0, 900)],
            )
        self.assertEqual(self.book.vouchers(), [])

    def test_manual_voucher_can_be_deleted_and_reports_are_recalculated(self):
        voucher_id = self.book.create_voucher(
            "1405/01/15",
            "سند دستی قابل حذف",
            [VoucherLine("1001", 1_000, 0), VoucherLine("4001", 0, 1_000)],
        )

        self.book.delete_voucher(voucher_id)

        self.assertEqual(self.book.vouchers(), [])
        self.assertEqual(self.book.financial_summary()["revenue"], 0)
        with self.assertRaises(AccountingError):
            self.book.delete_voucher(voucher_id)

    def test_invoice_voucher_cannot_be_deleted_directly(self):
        customer_id = self.book.add_party("customer", "مشتری")
        product_id = self.book.add_product(
            "DELETE-INV", "کالا", sale_price=100, initial_stock=1
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 1, 100)]
        )
        voucher_id = self.book.post_invoice(invoice_id)

        with self.assertRaisesRegex(AccountingError, "سند خودکار فاکتور"):
            self.book.delete_voucher(voucher_id)
        self.assertEqual(self.book.products()[0]["stock"], 0)
        self.assertEqual(self.book.invoices()[0]["status"], "posted")

    def test_matched_bank_voucher_cannot_be_deleted(self):
        voucher_id = self.book.create_voucher(
            "1405/01/10",
            "واریز بانکی",
            [VoucherLine("1002", 500, 0), VoucherLine("4001", 0, 500)],
        )
        connection = self.book._connect()
        try:
            voucher_line_id = connection.execute(
                "SELECT id FROM voucher_lines WHERE voucher_id=? AND account_code='1002'",
                (voucher_id,),
            ).fetchone()["id"]
        finally:
            connection.close()
        reconciliation_id = self.book.create_bank_reconciliation(
            "1002", "1405/01/01", "1405/01/31", 0, 500
        )
        statement_line_id = self.book.add_bank_statement_line(
            reconciliation_id, "1405/01/10", "واریز", 500
        )
        self.book.match_bank_statement_line(
            reconciliation_id, statement_line_id, voucher_line_id
        )

        with self.assertRaisesRegex(AccountingError, "تطبیق داده شده"):
            self.book.delete_voucher(voucher_id)
        self.assertEqual(len(self.book.vouchers()), 1)

    def test_bank_reconciliation_matches_statement_movements_and_completes(self):
        self.book.create_voucher(
            "1405/01/01",
            "ماندهٔ افتتاحیهٔ بانک",
            [VoucherLine("1002", 1_000, 0), VoucherLine("3001", 0, 1_000)],
        )
        deposit_voucher = self.book.create_voucher(
            "1405/01/10",
            "واریز بانکی",
            [VoucherLine("1002", 500, 0), VoucherLine("4001", 0, 500)],
        )
        withdrawal_voucher = self.book.create_voucher(
            "1405/01/20",
            "کارمزد بانکی",
            [VoucherLine("6011", 300, 0), VoucherLine("1002", 0, 300)],
        )
        deposit_line_id = self._voucher_line_id(deposit_voucher, "1002")
        withdrawal_line_id = self._voucher_line_id(withdrawal_voucher, "1002")
        reconciliation_id = self.book.create_bank_reconciliation(
            "1002", "1405/01/01", "1405/01/31", 1_000, 1_200
        )
        bank_deposit_id = self.book.add_bank_statement_line(
            reconciliation_id, "1405/01/10", "واریز", 500, "DEP-1"
        )
        bank_withdrawal_id = self.book.add_bank_statement_line(
            reconciliation_id, "1405/01/20", "کارمزد", -300, "FEE-1"
        )

        with self.assertRaises(AccountingError):
            self.book.complete_bank_reconciliation(reconciliation_id)
        self.book.match_bank_statement_line(
            reconciliation_id, bank_deposit_id, deposit_line_id
        )
        self.book.match_bank_statement_line(
            reconciliation_id, bank_withdrawal_id, withdrawal_line_id
        )
        self.book.unmatch_bank_statement_line(
            reconciliation_id, bank_withdrawal_id
        )
        with self.assertRaises(AccountingError):
            self.book.complete_bank_reconciliation(reconciliation_id)
        self.book.match_bank_statement_line(
            reconciliation_id, bank_withdrawal_id, withdrawal_line_id
        )
        self.book.complete_bank_reconciliation(reconciliation_id)

        reconciliation = self.book.bank_reconciliation(reconciliation_id)
        self.assertEqual(reconciliation["status"], "completed")
        self.assertEqual(
            [line["matched_statement_line_id"] for line in self.book.bank_book_lines(reconciliation_id)],
            [bank_deposit_id, bank_withdrawal_id],
        )
        with self.assertRaises(AccountingError):
            self.book.add_bank_statement_line(
                reconciliation_id, "1405/01/30", "ورودی جدید", 10
            )

    def test_bank_reconciliation_allows_unpresented_book_transactions(self):
        self.book.create_voucher(
            "1405/01/01",
            "ماندهٔ افتتاحیهٔ بانک",
            [VoucherLine("1002", 1_000, 0), VoucherLine("3001", 0, 1_000)],
        )
        deposit_voucher = self.book.create_voucher(
            "1405/01/10",
            "واریز ثبت‌شده",
            [VoucherLine("1002", 500, 0), VoucherLine("4001", 0, 500)],
        )
        self.book.create_voucher(
            "1405/01/20",
            "چک صادرشده و ارائه‌نشده",
            [VoucherLine("6001", 200, 0), VoucherLine("1002", 0, 200)],
        )
        reconciliation_id = self.book.create_bank_reconciliation(
            "1002", "1405/01/01", "1405/01/31", 1_000, 1_500
        )
        deposit_line_id = self.book.add_bank_statement_line(
            reconciliation_id, "1405/01/10", "واریز", 500
        )
        self.book.match_bank_statement_line(
            reconciliation_id,
            deposit_line_id,
            self._voucher_line_id(deposit_voucher, "1002"),
        )

        self.book.complete_bank_reconciliation(reconciliation_id)

        self.assertEqual(self.book.bank_ledger_balance(reconciliation_id), 1_300)
        unmatched = [
            line for line in self.book.bank_book_lines(reconciliation_id)
            if line["matched_statement_line_id"] is None
        ]
        self.assertEqual(len(unmatched), 1)
        self.assertEqual(unmatched[0]["amount"], -200)

    def test_bank_reconciliation_rejects_mismatches_and_overlapping_periods(self):
        with self.assertRaises(AccountingError):
            self.book.create_bank_reconciliation(
                "1001", "1405/01/01", "1405/01/31", 0, 0
            )
        first_id = self.book.create_bank_reconciliation(
            "1002", "1405/01/01", "1405/01/31", 0, 100
        )
        line_id = self.book.add_bank_statement_line(
            first_id, "1405/01/10", "واریز", 100
        )
        voucher_id = self.book.create_voucher(
            "1405/01/10",
            "واریز متفاوت",
            [VoucherLine("1002", 90, 0), VoucherLine("4001", 0, 90)],
        )
        with self.assertRaises(AccountingError):
            self.book.match_bank_statement_line(
                first_id, line_id, self._voucher_line_id(voucher_id, "1002")
            )
        with self.assertRaises(AccountingError):
            self.book.create_bank_reconciliation(
                "1002", "1405/01/15", "1405/02/15", 100, 100
            )

    def test_bank_statement_line_can_be_deleted_only_while_unmatched(self):
        reconciliation_id = self.book.create_bank_reconciliation(
            "1002", "1405/01/01", "1405/01/31", 0, 0
        )
        line_id = self.book.add_bank_statement_line(
            reconciliation_id, "1405/01/10", "اشتباه", 100
        )
        self.book.delete_bank_statement_line(reconciliation_id, line_id)
        self.assertEqual(self.book.bank_statement_lines(reconciliation_id), [])

    def _voucher_line_id(self, voucher_id, account_code):
        connection = sqlite3.connect(self.book.database_path)
        try:
            row = connection.execute(
                "SELECT id FROM voucher_lines WHERE voucher_id=? AND account_code=?",
                (voucher_id, account_code),
            ).fetchone()
        finally:
            connection.close()
        return row[0]

    def test_bad_date_and_unknown_account_are_rejected(self):
        with self.assertRaises(AccountingError):
            self.book.create_voucher(
                "1405/13/01",
                "تاریخ نادرست",
                [VoucherLine("1001", 1, 0), VoucherLine("4001", 0, 1)],
            )
        with self.assertRaises(AccountingError):
            self.book.create_voucher(
                "1405/01/01",
                "حساب ناشناخته",
                [VoucherLine("9999", 1, 0), VoucherLine("4001", 0, 1)],
            )

    def test_voucher_line_can_be_linked_to_a_party(self):
        party_id = self.book.add_party("customer", "مشتری سند")
        self.book.create_voucher(
            "1405/01/15",
            "سند با طرف حساب",
            [
                VoucherLine("1101", 500, 0, party_id),
                VoucherLine("4001", 0, 500),
            ],
        )
        connection = sqlite3.connect(self.book.database_path)
        try:
            row = connection.execute(
                "SELECT party_id FROM voucher_lines WHERE account_code='1101'"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row[0], party_id)

    def test_voucher_rejects_unknown_party(self):
        with self.assertRaises(AccountingError):
            self.book.create_voucher(
                "1405/01/15",
                "طرف نامعتبر",
                [VoucherLine("1101", 500, 0, 999), VoucherLine("4001", 0, 500)],
            )

    def test_existing_database_is_migrated_without_losing_voucher_lines(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.executescript(
                """
                CREATE TABLE accounts (
                    code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                    normal_side TEXT NOT NULL
                );
                CREATE TABLE vouchers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL,
                    description TEXT NOT NULL
                );
                CREATE TABLE voucher_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voucher_id INTEGER NOT NULL REFERENCES vouchers(id) ON DELETE CASCADE,
                    account_code TEXT NOT NULL REFERENCES accounts(code),
                    debit INTEGER NOT NULL DEFAULT 0,
                    credit INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE parties (
                    id INTEGER PRIMARY KEY, party_type TEXT NOT NULL, name TEXT NOT NULL,
                    national_code TEXT DEFAULT '', phone TEXT DEFAULT '', address TEXT DEFAULT ''
                );
                CREATE TABLE products (
                    id INTEGER PRIMARY KEY, code TEXT NOT NULL, name TEXT NOT NULL,
                    unit TEXT NOT NULL, purchase_price INTEGER NOT NULL, sale_price INTEGER NOT NULL
                );
                CREATE TABLE invoices (
                    id INTEGER PRIMARY KEY, invoice_type TEXT NOT NULL, date TEXT NOT NULL,
                    party_id INTEGER NOT NULL, description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'draft', voucher_id INTEGER
                );
                CREATE TABLE invoice_lines (
                    id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL, quantity INTEGER NOT NULL,
                    unit_price INTEGER NOT NULL
                );
                INSERT INTO accounts VALUES ('1001', 'صندوق', 'asset', 'debit');
                INSERT INTO accounts VALUES ('4001', 'فروش', 'revenue', 'credit');
                INSERT INTO vouchers VALUES (1, '1405/01/01', 'قدیمی');
                INSERT INTO voucher_lines VALUES (1, 1, '1001', 500, 0);
                INSERT INTO voucher_lines VALUES (2, 1, '4001', 0, 500);
                INSERT INTO parties VALUES (1, 'customer', 'مشتری قدیمی', '', '', '');
                INSERT INTO products VALUES (1, 'OLD', 'کالای قدیمی', 'عدد', 100, 200);
                INSERT INTO invoices VALUES (1, 'sale', '1405/01/01', 1, '', 'posted', 1);
                INSERT INTO invoice_lines VALUES (1, 1, 1, 2, 200);
                """
            )
        finally:
            connection.close()

        AccountingBook(legacy_path)

        connection = sqlite3.connect(legacy_path)
        try:
            rows = connection.execute(
                "SELECT party_id FROM voucher_lines ORDER BY id"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(rows, [(None,), (None,)])
        migrated_invoice = AccountingBook(legacy_path).invoices()[0]
        self.assertEqual(migrated_invoice["total"], 400)
        self.assertEqual(migrated_invoice["vat_amount"], 0)
        migrated_product = AccountingBook(legacy_path).products()[0]
        self.assertEqual(migrated_product["item_type"], "goods")

    def test_expanded_accounts_and_tax_settings_are_seeded_without_overwrite(self):
        self.assertIn("2006", {account["code"] for account in self.book.accounts()})
        original_income_tax_source = self.book.tax_settings()["income_tax_brackets"]["source_name"]
        original = self.book.tax_settings()["vat_rate_percent"]
        self.book.update_tax_setting(
            "vat_rate_percent", "9", "1405", "1405/02/01",
            "منبع آزمون", "https://example.test/tax",
        )
        updated = self.book.tax_settings()["vat_rate_percent"]
        self.assertEqual(updated["setting_value"], "9")
        self.assertEqual(updated["source_name"], "منبع آزمون")
        self.assertEqual(original["setting_value"], "10")
        self.assertEqual(
            self.book.tax_settings()["income_tax_brackets"]["source_name"],
            original_income_tax_source,
        )

    def test_purchase_and_sale_update_stock_and_post_balanced_vouchers(self):
        supplier_id = self.book.add_party("supplier", "فروشنده نمونه")
        customer_id = self.book.add_party("customer", "مشتری نمونه")
        product_id = self.book.add_product(
            "A-001", "کالای نمونه", "عدد", 40_000, 60_000, 5
        )
        self.assertEqual(self.book.products()[0]["stock"], 5)
        purchase_id = self.book.create_invoice(
            "purchase", "1405/01/10", supplier_id,
            [(product_id, 10, 40_000)], "خرید اولیه",
        )
        purchase_voucher = self.book.post_invoice(purchase_id)
        self.assertGreater(purchase_voucher, 0)
        product = self.book.products()[0]
        self.assertEqual(product["stock"], 15)

        sale_id = self.book.create_invoice(
            "sale", "1405/01/11", customer_id,
            [(product_id, 3, 60_000)], "فروش نمونه",
        )
        sale_voucher = self.book.post_invoice(sale_id)
        self.assertGreater(sale_voucher, 0)
        product = self.book.products()[0]
        self.assertEqual(product["stock"], 12)
        summary = self.book.financial_summary()
        self.assertEqual(summary["revenue"], 180_000)
        self.assertEqual(summary["expenses"], 120_000)

    def test_failed_invoice_post_can_be_cleaned_up_without_saving_a_draft(self):
        customer_id = self.book.add_party("customer", "مشتری بدون موجودی")
        product_id = self.book.add_product(
            "NO-STOCK", "کالای ناموجود", "عدد", 50, 100, 0
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/12", customer_id, [(product_id, 1, 100)]
        )

        with self.assertRaises(AccountingError):
            self.book.post_invoice(invoice_id)
        self.book.delete_invoice_draft(invoice_id)

        self.assertEqual(self.book.invoices(), [])
        self.assertEqual(self.book.vouchers(), [])
        with self.assertRaises(AccountingError):
            self.book.delete_invoice_draft(invoice_id)

    def test_posted_invoice_cannot_be_deleted_as_a_draft(self):
        customer_id = self.book.add_party("customer", "مشتری")
        product_id = self.book.add_product(
            "POSTED", "کالای موجود", "عدد", 50, 100, 1
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/12", customer_id, [(product_id, 1, 100)]
        )
        self.book.post_invoice(invoice_id)

        with self.assertRaisesRegex(AccountingError, "نهایی‌شده"):
            self.book.delete_invoice_draft(invoice_id)

    def test_service_sales_use_service_revenue_without_changing_inventory(self):
        customer_id = self.book.add_party("customer", "مشتری خدمات")
        product_id = self.book.add_product(
            "GOODS-1", "کالای قابل فروش", "عدد", 40, 100, 2
        )
        service_id = self.book.add_product(
            "SERVICE-1",
            "مشاوره",
            "ساعت",
            sale_price=300,
            item_type="service",
        )
        invoice_id = self.book.create_invoice(
            "sale",
            "1405/01/10",
            customer_id,
            [(product_id, 1, 100), (service_id, 2, 300)],
        )

        self.book.post_invoice(invoice_id)

        products = {item["code"]: item for item in self.book.products()}
        self.assertEqual(products["GOODS-1"]["stock"], 1)
        self.assertEqual(products["SERVICE-1"]["stock"], 0)
        self.assertEqual(products["SERVICE-1"]["inventory_value"], 0)
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["4001"]["credit"], 100)
        self.assertEqual(balances["4002"]["credit"], 600)
        self.assertEqual(balances["5001"]["debit"], 40)

    def test_service_purchases_are_expensed_without_changing_inventory(self):
        supplier_id = self.book.add_party("supplier", "ارائه‌دهنده")
        service_id = self.book.add_product(
            "SERVICE-PURCHASE",
            "خدمت برون‌سپاری",
            "مورد",
            purchase_price=200,
            item_type="service",
        )
        invoice_id = self.book.create_invoice(
            "purchase",
            "1405/01/10",
            supplier_id,
            [(service_id, 3, 200)],
            discount_amount=50,
            vat_rate_percent=Decimal(10),
        )

        self.book.post_invoice(invoice_id)

        product = self.book.products()[0]
        self.assertEqual(product["stock"], 0)
        self.assertEqual(product["inventory_value"], 0)
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["6020"]["debit"], 550)
        self.assertEqual(balances["1401"]["debit"], 55)
        self.assertEqual(balances["2001"]["credit"], 605)
        purchase_voucher = self.book.vouchers()[0]
        connection = self.book._connect()
        try:
            payable_party_id = connection.execute(
                """
                SELECT party_id FROM voucher_lines
                WHERE voucher_id=? AND account_code='2001'
                """,
                (purchase_voucher["id"],),
            ).fetchone()["party_id"]
        finally:
            connection.close()
        self.assertEqual(payable_party_id, supplier_id)

    def test_services_cannot_be_stock_adjusted(self):
        service_id = self.book.add_product(
            "SERVICE-2", "خدمت برون‌سپاری", item_type="service"
        )
        with self.assertRaises(AccountingError):
            self.book.adjust_stock(service_id, 1)

    def test_commercial_invoices_support_partial_and_final_settlement(self):
        supplier_id = self.book.add_party("supplier", "فروشنده اقساطی")
        customer_id = self.book.add_party("customer", "مشتری اقساطی")
        product_id = self.book.add_product(
            "PAY-1", "کالای تسویه", "عدد", 500, 1_000, 4
        )
        sale_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 2, 1_000)]
        )
        self.book.post_invoice(sale_id)
        self.book.record_invoice_payment(sale_id, "1405/01/15", 500, "1002")
        self.assertEqual(self.book.invoices()[0]["remaining"], 1_500)
        self.book.record_invoice_payment(sale_id, "1405/01/20", 1_500, "1001")
        self.assertEqual(self.book.invoices()[0]["remaining"], 0)
        with self.assertRaises(AccountingError):
            self.book.record_invoice_payment(
                sale_id, "1405/01/21", 1, "1002"
            )

        purchase_id = self.book.create_invoice(
            "purchase", "1405/01/22", supplier_id, [(product_id, 1, 500)]
        )
        self.book.post_invoice(purchase_id)
        self.book.record_invoice_payment(
            purchase_id, "1405/01/23", 500, "1002"
        )
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["1101"]["debit"], 0)
        self.assertEqual(balances["2001"]["credit"], 0)
        self.assertEqual(self.book.invoices()[0]["remaining"], 0)

    def test_invoice_payment_rejects_unposted_invoice_and_non_cash_account(self):
        customer_id = self.book.add_party("customer", "مشتری")
        product_id = self.book.add_product(
            "PAY-2", "کالا", sale_price=100, initial_stock=1
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 1, 100)]
        )
        with self.assertRaises(AccountingError):
            self.book.record_invoice_payment(invoice_id, "1405/01/11", 100, "1002")
        self.book.post_invoice(invoice_id)
        with self.assertRaises(AccountingError):
            self.book.record_invoice_payment(invoice_id, "1405/01/11", 100, "1201")

    def test_partial_sale_return_restores_stock_reverses_cost_and_refunds_separately(self):
        customer_id = self.book.add_party("customer", "مشتری برگشتی")
        product_id = self.book.add_product(
            "RETURN-SALE", "کالای برگشتی", purchase_price=40,
            sale_price=100, initial_stock=2,
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 2, 100)],
            vat_rate_percent=Decimal(10),
        )
        self.book.post_invoice(invoice_id)
        self.book.record_invoice_payment(invoice_id, "1405/01/11", 220, "1001")
        invoice_line_id = self.book.invoice_lines(invoice_id)[0]["id"]

        return_id = self.book.create_invoice_return(
            invoice_id, "1405/01/12", [(invoice_line_id, 1)]
        )
        self.book.post_invoice_return(return_id)

        self.assertEqual(self.book.products()[0]["stock"], 1)
        self.assertEqual(self.book.products()[0]["inventory_value"], 40)
        self.assertEqual(self.book.invoices()[0]["remaining"], -110)
        returned = self.book.invoice_returns()[0]
        self.assertEqual(returned["total"], 110)
        self.assertEqual(returned["remaining"], 110)
        with self.assertRaisesRegex(AccountingError, "ماندهٔ تسویه"):
            self.book.record_invoice_payment(invoice_id, "1405/01/13", 1, "1001")
        with self.assertRaisesRegex(AccountingError, "تعداد برگشتی"):
            self.book.create_invoice_return(
                invoice_id, "1405/01/13", [(invoice_line_id, 2)]
            )

        self.book.record_invoice_return_payment(return_id, "1405/01/14", 110, "1001")
        self.assertEqual(self.book.invoice_returns()[0]["remaining"], 0)
        self.assertEqual(self.book.invoices()[0]["remaining"], 0)

        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["4003"]["debit"], 100)
        self.assertEqual(balances["5001"]["debit"], 40)
        return_voucher_id = returned["voucher_id"]
        with self.assertRaisesRegex(AccountingError, "سند خودکار"):
            self.book.delete_voucher(return_voucher_id)

    def test_invoice_returns_prorate_discount_and_vat_across_partial_returns(self):
        customer_id = self.book.add_party("customer", "مشتری تخفیفی")
        product_id = self.book.add_product(
            "RETURN-DISCOUNT", "کالا", sale_price=100, initial_stock=2
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 2, 100)],
            discount_amount=50, vat_rate_percent=Decimal(10),
        )
        self.book.post_invoice(invoice_id)
        invoice_line_id = self.book.invoice_lines(invoice_id)[0]["id"]

        first_return = self.book.create_invoice_return(
            invoice_id, "1405/01/11", [(invoice_line_id, 1)]
        )
        self.book.post_invoice_return(first_return)
        second_return = self.book.create_invoice_return(
            invoice_id, "1405/01/12", [(invoice_line_id, 1)]
        )
        self.book.post_invoice_return(second_return)

        returns = {row["id"]: row for row in self.book.invoice_returns()}
        self.assertEqual(returns[first_return]["discount_amount"], 25)
        self.assertEqual(returns[second_return]["discount_amount"], 25)
        self.assertEqual(returns[first_return]["vat_amount"] + returns[second_return]["vat_amount"], 15)
        self.assertEqual(
            sum(row["total"] for row in returns.values()),
            self.book.invoices()[0]["total"],
        )
        self.assertEqual(self.book.products()[0]["stock"], 2)

    def test_return_refund_cannot_exceed_credit_created_by_invoice_payments(self):
        customer_id = self.book.add_party("customer", "مشتری بدهکار")
        product_id = self.book.add_product(
            "RETURN-CREDIT", "کالا", sale_price=100, initial_stock=2
        )
        invoice_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(product_id, 2, 100)]
        )
        self.book.post_invoice(invoice_id)
        line_id = self.book.invoice_lines(invoice_id)[0]["id"]
        return_id = self.book.create_invoice_return(
            invoice_id, "1405/01/11", [(line_id, 1)]
        )
        self.book.post_invoice_return(return_id)

        with self.assertRaisesRegex(AccountingError, "اعتبار"):
            self.book.record_invoice_return_payment(
                return_id, "1405/01/12", 1, "1001"
            )

    def test_purchase_return_reduces_inventory_and_supplier_balance(self):
        supplier_id = self.book.add_party("supplier", "فروشنده برگشتی")
        product_id = self.book.add_product(
            "RETURN-PURCHASE", "کالای مرجوعی", purchase_price=100
        )
        invoice_id = self.book.create_invoice(
            "purchase", "1405/01/10", supplier_id, [(product_id, 3, 100)],
            vat_rate_percent=Decimal(10),
        )
        self.book.post_invoice(invoice_id)
        invoice_line_id = self.book.invoice_lines(invoice_id)[0]["id"]
        return_id = self.book.create_invoice_return(
            invoice_id, "1405/01/11", [(invoice_line_id, 1)]
        )
        self.book.post_invoice_return(return_id)

        self.assertEqual(self.book.products()[0]["stock"], 2)
        self.assertEqual(self.book.products()[0]["inventory_value"], 200)
        self.assertEqual(self.book.invoices()[0]["remaining"], 220)
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["2001"]["credit"], 220)
        self.assertEqual(balances["1401"]["debit"], 20)
        self.assertEqual(balances["1201"]["debit"], 200)

    def test_service_returns_reverse_revenue_or_expense_without_stock_movements(self):
        customer_id = self.book.add_party("customer", "مشتری خدمت")
        supplier_id = self.book.add_party("supplier", "فروشنده خدمت")
        service_id = self.book.add_product(
            "RETURN-SERVICE", "خدمت", sale_price=200, purchase_price=100,
            item_type="service",
        )
        sale_id = self.book.create_invoice(
            "sale", "1405/01/10", customer_id, [(service_id, 2, 200)]
        )
        self.book.post_invoice(sale_id)
        sale_line_id = self.book.invoice_lines(sale_id)[0]["id"]
        sale_return = self.book.create_invoice_return(
            sale_id, "1405/01/11", [(sale_line_id, 1)]
        )
        self.book.post_invoice_return(sale_return)

        purchase_id = self.book.create_invoice(
            "purchase", "1405/01/12", supplier_id, [(service_id, 2, 100)]
        )
        self.book.post_invoice(purchase_id)
        purchase_line_id = self.book.invoice_lines(purchase_id)[0]["id"]
        purchase_return = self.book.create_invoice_return(
            purchase_id, "1405/01/13", [(purchase_line_id, 1)]
        )
        self.book.post_invoice_return(purchase_return)

        self.assertEqual(self.book.products()[0]["stock"], 0)
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["4002"]["credit"], 400)
        self.assertEqual(balances["4003"]["debit"], 200)
        self.assertEqual(balances["6020"]["debit"], 100)
        self.assertEqual(self.book.vouchers()[0]["total"], 100)

    def test_fifo_lifo_and_weighted_average_post_distinct_cogs_and_values(self):
        expected = {
            "fifo": (500, 400),
            "lifo": (700, 200),
            "weighted_average": (600, 300),
        }
        for method, (expected_cogs, expected_value) in expected.items():
            with self.subTest(method=method):
                database_path = Path(self.temp_dir.name) / f"{method}.db"
                book = AccountingBook(database_path)
                book.set_inventory_cost_method(method)
                supplier_id = book.add_party("supplier", "فروشنده")
                customer_id = book.add_party("customer", "مشتری")
                product_id = book.add_product("COST", "کالای بهایابی", "عدد", 1, 500)
                for quantity, cost, date in (
                    (3, 100, "1405/01/01"),
                    (3, 200, "1405/01/02"),
                ):
                    purchase = book.create_invoice(
                        "purchase", date, supplier_id, [(product_id, quantity, cost)]
                    )
                    book.post_invoice(purchase)
                sale = book.create_invoice(
                    "sale", "1405/01/03", customer_id, [(product_id, 4, 500)]
                )
                book.post_invoice(sale)

                balances = {row["code"]: row for row in book.trial_balance()}
                product = book.products()[0]
                self.assertEqual(balances["5001"]["debit"], expected_cogs)
                self.assertEqual(product["inventory_value"], expected_value)
                self.assertEqual(product["stock"], 2)

    def test_purchase_discount_is_allocated_to_inventory_cost_layers(self):
        supplier_id = self.book.add_party("supplier", "فروشنده")
        product_a = self.book.add_product("DISC-A", "کالای الف", purchase_price=1)
        product_b = self.book.add_product("DISC-B", "کالای ب", purchase_price=1)
        invoice_id = self.book.create_invoice(
            "purchase",
            "1405/01/01",
            supplier_id,
            [(product_a, 1, 100), (product_b, 1, 300)],
            discount_amount=40,
        )

        self.book.post_invoice(invoice_id)

        products = {product["code"]: product for product in self.book.products()}
        self.assertEqual(products["DISC-A"]["inventory_value"], 90)
        self.assertEqual(products["DISC-B"]["inventory_value"], 270)

    def test_changing_cost_method_preserves_existing_posted_cost(self):
        supplier_id = self.book.add_party("supplier", "فروشنده")
        customer_id = self.book.add_party("customer", "مشتری")
        product_id = self.book.add_product("SWITCH", "کالای تغییر روش")
        for cost in (100, 200):
            purchase = self.book.create_invoice(
                "purchase", "1405/01/01", supplier_id, [(product_id, 1, cost)]
            )
            self.book.post_invoice(purchase)
        first_sale = self.book.create_invoice(
            "sale", "1405/01/02", customer_id, [(product_id, 1, 500)]
        )
        self.book.post_invoice(first_sale)
        self.book.set_inventory_cost_method("fifo")
        second_sale = self.book.create_invoice(
            "sale", "1405/01/03", customer_id, [(product_id, 1, 500)]
        )

        self.book.post_invoice(second_sale)

        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["5001"]["debit"], 300)
        self.assertEqual(self.book.products()[0]["inventory_value"], 0)

    def test_manual_stock_adjustment_sets_actual_quantity(self):
        product_id = self.book.add_product(
            "A-002", "کالای تعدیل‌شده", "بسته", 25_000, 35_000, 8
        )
        self.book.adjust_stock(product_id, 3)
        self.assertEqual(self.book.products()[0]["stock"], 3)

    def test_database_backup_can_be_opened_as_an_accounting_book(self):
        self.book.add_party("customer", "مشتری نسخهٔ پشتیبان")
        backup_path = Path(self.temp_dir.name) / "backup.sqlite3"

        self.book.backup_to(backup_path)

        backup_book = AccountingBook(backup_path)
        self.assertEqual(backup_book.parties()[0]["name"], "مشتری نسخهٔ پشتیبان")

    def test_multi_line_sale_posts_all_lines_and_calculates_total(self):
        customer_id = self.book.add_party("customer", "مشتری چندردیفه")
        product_id = self.book.add_product(
            "A-003", "کالای چندردیفه", "عدد", 40_000, 60_000, 10
        )
        invoice_id = self.book.create_invoice(
            "sale",
            "1405/02/01",
            customer_id,
            [(product_id, 2, 60_000), (product_id, 3, 50_000)],
        )

        self.book.post_invoice(invoice_id)

        self.assertEqual(self.book.products()[0]["stock"], 5)
        self.assertEqual(self.book.invoices()[0]["total"], 270_000)
        self.assertEqual(self.book.financial_summary()["revenue"], 270_000)

    def test_multi_line_sale_checks_combined_quantity_per_product(self):
        customer_id = self.book.add_party("customer", "مشتری موجودی")
        product_id = self.book.add_product(
            "A-004", "کالای محدود", "عدد", 10_000, 15_000, 4
        )
        invoice_id = self.book.create_invoice(
            "sale",
            "1405/02/01",
            customer_id,
            [(product_id, 3, 15_000), (product_id, 2, 15_000)],
        )

        with self.assertRaises(AccountingError):
            self.book.post_invoice(invoice_id)

        self.assertEqual(self.book.products()[0]["stock"], 4)
        self.assertEqual(self.book.vouchers(), [])

    def test_taxable_invoice_applies_discount_before_vat_and_posts_tax_separately(self):
        customer_id = self.book.add_party("customer", "مشتری مشمول")
        product_id = self.book.add_product(
            "A-005", "کالای مشمول", "عدد", 500, 1_000, 3
        )
        invoice_id = self.book.create_invoice(
            "sale",
            "1405/02/02",
            customer_id,
            [(product_id, 2, 1_000)],
            discount_amount=100,
            vat_rate_percent=Decimal("10"),
        )

        self.book.post_invoice(invoice_id)

        invoice = self.book.invoices()[0]
        self.assertEqual(invoice["subtotal"], 2_000)
        self.assertEqual(invoice["discount_amount"], 100)
        self.assertEqual(invoice["vat_amount"], 190)
        self.assertEqual(invoice["total"], 2_090)
        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["2101"]["credit"], 190)
        self.assertEqual(balances["4003"]["debit"], 100)
        self.assertEqual(self.book.financial_summary()["revenue"], 1_900)

    def test_purchase_invoice_records_input_vat_and_rejects_excess_discount(self):
        supplier_id = self.book.add_party("supplier", "فروشنده مشمول")
        product_id = self.book.add_product("A-006", "کالا", "عدد", 500, 900, 0)
        with self.assertRaises(AccountingError):
            self.book.create_invoice(
                "purchase", "1405/02/02", supplier_id,
                [(product_id, 1, 1_000)], discount_amount=1_001,
            )
        invoice_id = self.book.create_invoice(
            "purchase",
            "1405/02/02",
            supplier_id,
            [(product_id, 2, 1_000)],
            discount_amount=100,
            vat_rate_percent=Decimal("10"),
        )

        self.book.post_invoice(invoice_id)

        balances = {row["code"]: row for row in self.book.trial_balance()}
        self.assertEqual(balances["1401"]["debit"], 190)
        self.assertEqual(balances["2001"]["credit"], 2_090)


class _FormValue:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _InvoiceLinesTree:
    def delete(self, *_items):
        pass

    def get_children(self):
        return ()


class _FakeButton:
    def __init__(self):
        self.state = "normal"

    def configure(self, **options):
        self.state = options.get("state", self.state)


class _ImmediateThread:
    def __init__(self, target, **_options):
        self.target = target

    def start(self):
        self.target()


class _FakeRoot:
    def __init__(self):
        self.scheduled = []

    def winfo_exists(self):
        return True

    def after(self, *args):
        self.scheduled.append(args)


class _OnlineRequestTests(unittest.TestCase):
    def build_app(self):
        app = object.__new__(HesabinoApp)
        app.root = _FakeRoot()
        app._ui_callback_queue = queue.Queue()
        app._online_request_in_progress = set()
        app._set_online_source_status = lambda *_args: None
        return app

    def test_online_request_returns_result_to_ui_queue(self):
        app = self.build_app()
        button = _FakeButton()
        status = _FormValue("")
        received = []

        with patch("app.threading.Thread", _ImmediateThread):
            app._start_online_request(
                "test",
                (button,),
                status,
                "در حال دریافت...",
                lambda: "نرخ‌ها",
                received.append,
                "منبع",
                (),
            )

        self.assertEqual(button.state, "disabled")
        self.assertEqual(received, [])
        app._drain_ui_callbacks()
        self.assertEqual(button.state, "normal")
        self.assertEqual(received, ["نرخ‌ها"])
        self.assertFalse(app._online_request_in_progress)

    def test_online_request_restores_controls_and_reports_failure(self):
        app = self.build_app()
        button = _FakeButton()
        status = _FormValue("")

        def fail_request():
            raise ValueError("منبع در دسترس نیست")

        with patch("app.threading.Thread", _ImmediateThread), patch(
            "app.messagebox.showerror"
        ) as showerror:
            app._start_online_request(
                "test",
                (button,),
                status,
                "در حال دریافت...",
                fail_request,
                lambda _result: self.fail("failure must not invoke success"),
                "منبع",
                (),
            )
            app._drain_ui_callbacks()

        self.assertEqual(button.state, "normal")
        self.assertIn("دریافت ناموفق", status.get())
        self.assertIn("منبع در دسترس نیست", status.get())
        showerror.assert_called_once()


class InvoiceFormTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.book = AccountingBook(Path(self.temp_dir.name) / "invoice-form.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def build_form(self, invoice_type, party_type, include_party=True):
        party_id = (
            self.book.add_party(party_type, "طرف فاکتور")
            if include_party else None
        )
        product_code = f"FORM-ITEM-{len(self.book.products())}"
        product_id = self.book.add_product(
            product_code, "کالای فرم", "عدد", 50, 100, 5
        )
        app = object.__new__(HesabinoApp)
        app.book = self.book
        app.root = None
        app.pending_invoice_lines = [(product_id, 1, 100)]
        app.products_by_id = {
            product_id: next(
                item for item in self.book.products() if item["id"] == product_id
            )
        }
        app.parties_by_label = (
            {"طرف فاکتور": party_id} if party_id is not None else {}
        )
        app.invoice_type_var = _FormValue(invoice_type)
        app.invoice_party_var = _FormValue(
            "طرف فاکتور" if party_id is not None else ""
        )
        app.invoice_date_var = _FormValue("1405/01/12")
        app.invoice_discount_var = _FormValue("0")
        app.invoice_taxable_var = _FormValue(False)
        app.invoice_lines_tree = _InvoiceLinesTree()
        app.invoice_quantity_var = _FormValue("")
        app.invoice_price_var = _FormValue("")
        app.refresh_all = lambda: None
        app._update_invoice_total = lambda: None
        return app

    def test_invoice_form_posts_purchase_and_sale_and_creates_vouchers(self):
        purchase_app = self.build_form("خرید", "supplier")

        with patch("app.messagebox.showinfo"):
            purchase_app.save_invoice()
        sale_app = self.build_form("فروش", "customer")
        with patch("app.messagebox.showinfo"):
            sale_app.save_invoice()

        invoices = self.book.invoices()
        self.assertEqual(len(invoices), 2)
        self.assertEqual(
            [invoice["invoice_type"] for invoice in invoices],
            ["sale", "purchase"],
        )
        self.assertTrue(all(invoice["status"] == "posted" for invoice in invoices))
        self.assertEqual(len(self.book.vouchers()), 2)

    def test_invoice_form_explains_when_required_party_is_not_selected(self):
        for invoice_type, party_type_label in (
            ("فروش", "مشتری"),
            ("خرید", "فروشنده"),
        ):
            with self.subTest(invoice_type=invoice_type):
                app = self.build_form(
                    invoice_type,
                    "customer" if invoice_type == "فروش" else "supplier",
                    include_party=False,
                )
                with patch("app.messagebox.showerror") as showerror:
                    app.save_invoice()

                self.assertIn(party_type_label, showerror.call_args.args[1])
                self.assertIn("طرف‌های حساب", showerror.call_args.args[1])
                self.assertEqual(self.book.invoices(), [])

    def test_invoice_form_cleans_up_draft_when_posting_fails(self):
        app = self.build_form("خرید", "supplier")
        with patch.object(
            self.book, "post_invoice", side_effect=AccountingError("خطای ثبت سند")
        ), patch("app.messagebox.showerror") as showerror:
            app.save_invoice()

        self.assertEqual(self.book.invoices(), [])
        self.assertEqual(self.book.vouchers(), [])
        self.assertIn("خطای ثبت سند", showerror.call_args.args[1])

    def test_invoice_form_keeps_posted_invoice_visible_when_settlement_fails(self):
        app = self.build_form("خرید", "supplier")
        app.invoice_settlement_mode_var = _FormValue("نقدی")
        app.invoice_payment_accounts_by_label = {"صندوق": "1001"}
        with patch.object(
            self.book,
            "record_invoice_payment",
            side_effect=AccountingError("خطای تسویه"),
        ), patch("app.messagebox.showerror") as showerror:
            app.save_invoice()

        invoices = self.book.invoices()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0]["status"], "posted")
        self.assertIn("ثبت نهایی شده، اما تسویهٔ آن انجام نشد", showerror.call_args.args[1])


class CalculationTests(unittest.TestCase):
    def test_vat_and_payroll_use_configured_rates(self):
        self.assertEqual(
            vat_calculation(1_000_000, Decimal("10")),
            {"base": 1_000_000, "tax": 100_000, "total": 1_100_000},
        )
        payroll = payroll_calculation(
            10_000_000, Decimal("7"), Decimal("5"), 100_000, Decimal("23")
        )
        self.assertEqual(payroll["net_pay"], 8_700_000)
        self.assertEqual(payroll["employer_cost"], 12_300_000)

    def test_depreciation_and_break_even(self):
        self.assertEqual(straight_line_depreciation(12_000_000, 0, 12), 1_000_000)
        self.assertEqual(break_even_units(1_000, 100, 60), 25)

    def test_invalid_break_even_is_rejected(self):
        with self.assertRaises(ValueError):
            break_even_units(1_000, 50, 50)

    def test_payroll_rejects_deductions_above_gross_pay(self):
        with self.assertRaises(ValueError):
            payroll_calculation(1_000, Decimal("10"), Decimal("0"), 1_000)

    def test_1405_progressive_payroll_and_tax_brackets(self):
        brackets = [
            (400_000_000, Decimal("0")),
            (800_000_000, Decimal("10")),
            (1_000_000_000, Decimal("15")),
            (1_200_000_000, Decimal("20")),
            (1_400_000_000, Decimal("25")),
            (None, Decimal("30")),
        ]
        result = payroll_calculation_1405(
            500_000_000, Decimal("7"), Decimal("23"), brackets
        )
        self.assertEqual(result["taxable_income"], 465_000_000)
        self.assertEqual(result["income_tax"], 6_500_000)
        self.assertEqual(result["net_pay"], 458_500_000)
        self.assertEqual(progressive_income_tax(1_500_000_000, brackets), 190_000_000)

    def test_progressive_tax_rejects_invalid_bracket_order(self):
        with self.assertRaises(ValueError):
            progressive_income_tax(
                500,
                [(400, Decimal("0")), (None, Decimal("20")), (800, Decimal("30"))],
            )


class NumberFormattingTests(unittest.TestCase):
    def test_grouping_preserves_decimal_fraction_and_cursor_position(self):
        self.assertEqual(format_numeric_input("1234567"), ("1,234,567", None))
        self.assertEqual(
            format_numeric_input("1234567.89", 10),
            ("1,234,567.89", 12),
        )
        self.assertEqual(
            format_numeric_input("1234567", 4),
            ("1,234,567", 5),
        )
        self.assertEqual(format_numeric_input("-1234567"), ("-1,234,567", None))

    def test_amount_parser_accepts_grouped_persian_digits(self):
        self.assertEqual(parse_amount("۱,۲۳۴,۵۶۷", "مبلغ"), 1_234_567)
        self.assertEqual(parse_signed_amount("-۱,۲۳۴", "مانده"), -1_234)


class ScrollbarVisibilityTests(unittest.TestCase):
    def test_only_https_official_domains_without_custom_ports_are_trusted(self):
        self.assertTrue(
            is_trusted_source_url("https://www.ecb.europa.eu/stats")
        )
        self.assertTrue(
            is_trusted_source_url("https://www.intamedia.ir/laws")
        )
        self.assertFalse(
            is_trusted_source_url("http://www.ecb.europa.eu/stats")
        )
        self.assertFalse(
            is_trusted_source_url("https://ecb.europa.eu.attacker.example/")
        )
        self.assertFalse(
            is_trusted_source_url("https://user@www.ecb.europa.eu/")
        )
        self.assertFalse(
            is_trusted_source_url("https://www.ecb.europa.eu:8443/")
        )

    def test_scrollbar_is_hidden_when_content_fits_and_shown_for_overflow(self):
        self.assertFalse(scrollbar_needed("0.0", "1.0"))
        self.assertTrue(scrollbar_needed("0.0", "0.85"))
        self.assertTrue(scrollbar_needed("0.15", "1.0"))


class ResponsiveLayoutTests(unittest.TestCase):
    def test_responsive_layout_breakpoints_are_stable_across_all_widths(self):
        transitions = []
        previous_state = None
        for width in range(760, 3841):
            state = responsive_layout_state(width)
            if state != previous_state:
                transitions.append(width)
                previous_state = state

        self.assertEqual(transitions, [760, 900, 1050, 1100])

    def test_dashboard_layout_reapplies_when_crossing_1050_pixels(self):
        app = HesabinoApp.__new__(HesabinoApp)
        app._responsive_layout_state = responsive_layout_state(1049)
        for name in (
            "nav_frame",
            "workspace",
            "nav_header_label",
            "header_badge",
            "backup_button",
            "page_title_label",
        ):
            setattr(app, name, Mock())

        with (
            patch.object(app, "_layout_navigation"),
            patch.object(app, "_layout_responsive_forms"),
            patch.object(app, "_layout_responsive_buttons"),
            patch.object(app, "_layout_inventory_controls"),
            patch.object(app, "_layout_dashboard_metrics") as layout_dashboard,
            patch.object(app, "_schedule_workspace_sync"),
        ):
            app._apply_responsive_layout(1050)

        layout_dashboard.assert_called_once_with(1050)

    def test_collapsed_navigation_stays_collapsed_when_layout_changes(self):
        app = HesabinoApp.__new__(HesabinoApp)
        app.navigation_groups = {}
        app.expanded_navigation_group = None
        app.active_workspace_tab = None
        app._toggle_navigation_group = lambda *_args, **_kwargs: self.fail(
            "A collapsed navigation group should not be reopened."
        )

        app._layout_navigation(800)

    def test_workspace_pages_are_available_once_in_navigation_groups(self):
        app = HesabinoApp.__new__(HesabinoApp)
        page_names = (
            "dashboard_tab",
            "voucher_tab",
            "report_tab",
            "accounts_tab",
            "calculator_tab",
            "parties_tab",
            "inventory_tab",
            "invoices_tab",
            "bank_reconciliation_tab",
            "checks_tab",
            "online_sources_tab",
        )
        for page_name in page_names:
            setattr(app, page_name, object())

        pages = app._workspace_tabs()
        grouped_pages = tuple(
            page
            for _group_key, _title, group_pages
            in app._navigation_group_definitions()
            for page, _page_title in group_pages
        )

        self.assertEqual(len(pages), 11)
        self.assertEqual(set(pages), set(grouped_pages))
        self.assertEqual(len(grouped_pages), len(set(grouped_pages)))

    def test_closing_active_workspace_tab_returns_to_previous_tab(self):
        app = HesabinoApp.__new__(HesabinoApp)
        dashboard, reports, invoices = object(), object(), object()
        app.dashboard_tab = dashboard
        app.open_workspace_tabs = [dashboard, reports, invoices]
        app.workspace_tab_widgets = {
            reports: (object(), object(), object()),
            invoices: (Mock(), object(), object()),
        }
        app.active_workspace_tab = invoices

        with (
            patch.object(app, "_on_workspace_tabs_content_resize"),
            patch.object(app, "_select_workspace") as select_workspace,
        ):
            app._close_workspace_tab(invoices)

        self.assertEqual(app.open_workspace_tabs, [dashboard, reports])
        self.assertNotIn(invoices, app.workspace_tab_widgets)
        select_workspace.assert_called_once_with(reports, open_tab=False)

    def test_dashboard_panels_reset_compact_columnspans_on_wide_layout(self):
        class GridState:
            def __init__(self):
                self.options = {}

            def columnconfigure(self, *args, **kwargs):
                pass

            def rowconfigure(self, *args, **kwargs):
                pass

            def grid_remove(self):
                pass

            def grid(self, **options):
                self.options.update(options)

        app = HesabinoApp.__new__(HesabinoApp)
        app.dashboard_metric_cells = [GridState() for _ in range(4)]
        app.dashboard_metric_frame = GridState()
        app.dashboard_vertical_separators = [GridState() for _ in range(3)]
        app.dashboard_horizontal_separator = GridState()
        app.dashboard_work_area = GridState()
        app.dashboard_calendar_panel = GridState()
        app.dashboard_activity_panel = GridState()

        app._layout_dashboard_metrics(900)
        app._layout_dashboard_metrics(1200)

        self.assertEqual(app.dashboard_calendar_panel.options["column"], 1)
        self.assertEqual(app.dashboard_calendar_panel.options["columnspan"], 1)
        self.assertEqual(app.dashboard_activity_panel.options["column"], 0)
        self.assertEqual(app.dashboard_activity_panel.options["columnspan"], 1)

    def test_window_dimensions_fit_the_available_screen(self):
        self.assertEqual(
            fit_window_dimensions(1920, 1080, 1260, 840, 760, 560),
            (1260, 840, 760, 560),
        )
        self.assertEqual(
            fit_window_dimensions(800, 600, 1260, 840, 760, 560, margin=64),
            (736, 536, 736, 536),
        )

    def test_button_columns_follow_owner_and_actual_frame_width(self):
        self.assertEqual(
            responsive_button_columns(800, 600, 180, 4, 4), 2
        )
        self.assertEqual(
            responsive_button_columns(800, 320, 200, 4, 4), 1
        )
        self.assertEqual(
            responsive_button_columns(1000, 700, 160, 4, 4), 2
        )
        self.assertEqual(
            responsive_button_columns(1260, 900, 180, 4, 4), 4
        )
        self.assertEqual(
            responsive_button_columns(1260, 900, 180, 0, 4), 0
        )

    def test_responsive_button_groups_keep_action_order_right_to_left(self):
        app = HesabinoApp.__new__(HesabinoApp)
        owner = Mock()
        owner.winfo_width.return_value = 1200
        frame = Mock()
        frame.winfo_exists.return_value = True
        frame.winfo_width.return_value = 500
        buttons = [Mock() for _ in range(3)]
        for button in buttons:
            button.winfo_reqwidth.return_value = 100
        group = {
            "frame": frame,
            "owner": owner,
            "buttons": tuple(buttons),
            "wide_columns": 3,
            "compact_columns": None,
            "columns": None,
        }

        app._layout_responsive_button_group(group)

        self.assertEqual(
            [button.grid.call_args.kwargs["column"] for button in buttons],
            [2, 1, 0],
        )

    def test_solar_calendar_uses_the_current_jalali_date(self):
        self.assertEqual(
            gregorian_to_jalali(date(2026, 12, 4)),
            (1405, 9, 13),
        )
        self.assertEqual(
            gregorian_to_jalali(date(2026, 3, 21)),
            (1405, 1, 1),
        )
        year, month, day, cells = jalali_month_calendar(date(2026, 12, 4))
        self.assertEqual((year, month, day), (1405, 9, 13))
        self.assertEqual(len(cells), 42)
        self.assertEqual(cells[1], 1)
        self.assertIn(day, cells)
        self.assertEqual(persian_digits(year), "۱۴۰۵")


if __name__ == "__main__":
    unittest.main()

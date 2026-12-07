"""Local double-entry accounting and calculation helpers for Hesabino."""

from __future__ import annotations

import re
import json
import sqlite3
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple


DEFAULT_ACCOUNTS = (
    ("1001", "صندوق", "asset", "debit"),
    ("1002", "بانک", "asset", "debit"),
    ("1003", "تنخواه‌گردان", "asset", "debit"),
    ("1004", "اسناد دریافتنی", "asset", "debit"),
    ("1005", "چک‌های دریافتنی", "asset", "debit"),
    ("1101", "حساب‌های دریافتنی", "asset", "debit"),
    ("1102", "سایر حساب‌های دریافتنی", "asset", "debit"),
    ("1201", "موجودی کالا", "asset", "debit"),
    ("1202", "مواد اولیه", "asset", "debit"),
    ("1203", "کالای در جریان ساخت", "asset", "debit"),
    ("1301", "پیش‌پرداخت‌ها", "asset", "debit"),
    ("1302", "سپرده‌های پرداختی", "asset", "debit"),
    ("1401", "مالیات بر ارزش افزوده خرید", "asset", "debit"),
    ("1501", "دارایی ثابت", "asset", "debit"),
    ("1502", "ساختمان", "asset", "debit"),
    ("1503", "ماشین‌آلات و تجهیزات", "asset", "debit"),
    ("1504", "وسایل نقلیه", "asset", "debit"),
    ("1505", "اثاثه و منصوبات", "asset", "debit"),
    ("1591", "استهلاک انباشته", "asset", "credit"),
    ("1592", "استهلاک انباشته ساختمان", "asset", "credit"),
    ("1593", "استهلاک انباشته تجهیزات", "asset", "credit"),
    ("2001", "حساب‌های پرداختنی", "liability", "credit"),
    ("2002", "اسناد پرداختنی", "liability", "credit"),
    ("2003", "حقوق پرداختنی", "liability", "credit"),
    ("2004", "بیمه پرداختنی", "liability", "credit"),
    ("2005", "مالیات حقوق پرداختنی", "liability", "credit"),
    ("2006", "پیش‌دریافت از مشتریان", "liability", "credit"),
    ("2101", "مالیات و عوارض پرداختنی", "liability", "credit"),
    ("2102", "مالیات بر درآمد پرداختنی", "liability", "credit"),
    ("2201", "وام‌های بلندمدت", "liability", "credit"),
    ("3001", "سرمایه", "equity", "credit"),
    ("3101", "سود و زیان انباشته", "equity", "credit"),
    ("3201", "برداشت مالک", "equity", "debit"),
    ("4001", "فروش", "revenue", "credit"),
    ("4002", "فروش خدمات", "revenue", "credit"),
    ("4003", "برگشت از فروش و تخفیفات", "revenue", "debit"),
    ("4101", "سایر درآمدهای عملیاتی", "revenue", "credit"),
    ("4201", "درآمدهای غیرعملیاتی", "revenue", "credit"),
    ("5001", "بهای تمام‌شده کالای فروش‌رفته", "expense", "debit"),
    ("5002", "خرید مواد اولیه", "expense", "debit"),
    ("5003", "برگشت از خرید و تخفیفات", "expense", "credit"),
    ("6001", "هزینه اجاره", "expense", "debit"),
    ("6002", "هزینه حقوق", "expense", "debit"),
    ("6003", "هزینه استهلاک", "expense", "debit"),
    ("6004", "هزینه آب، برق و گاز", "expense", "debit"),
    ("6005", "هزینه تلفن و اینترنت", "expense", "debit"),
    ("6006", "هزینه حمل‌ونقل", "expense", "debit"),
    ("6007", "هزینه تبلیغات", "expense", "debit"),
    ("6008", "هزینه تعمیر و نگهداری", "expense", "debit"),
    ("6009", "هزینه ملزومات و لوازم اداری", "expense", "debit"),
    ("6010", "هزینه بیمه", "expense", "debit"),
    ("6011", "هزینه بانکی و کارمزد", "expense", "debit"),
    ("6012", "هزینه مالیات و عوارض", "expense", "debit"),
    ("6013", "هزینه پذیرایی و جلسات", "expense", "debit"),
    ("6014", "هزینه آموزش", "expense", "debit"),
    ("6015", "هزینه مطالبات مشکوک‌الوصول", "expense", "debit"),
    ("6020", "هزینه خدمات خریداری‌شده", "expense", "debit"),
)

JALALI_DATE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})$")
LEGACY_VAT_SOURCE_URL = "https://www.intamedia.ir/Pages/Action/LawsIndex/3/1/3"
VAT_SOURCE_URL = "https://www.intamedia.ir/vat-law1400"
DEFAULT_TAX_SETTINGS = (
    ("vat_rate_percent", "10", "1405", "1405/01/01", "قانون مالیات بر ارزش افزوده، ماده ۷؛ نرخ پایه", VAT_SOURCE_URL),
    ("employee_insurance_percent", "7", "1405", "1405/01/01", "سازمان تأمین اجتماعی؛ نرخ عمومی بیمه اجباری", "https://www.tamin.ir/News/Item/6635/64/6635.html"),
    ("employer_insurance_percent", "20", "1405", "1405/01/01", "سازمان تأمین اجتماعی؛ سهم عمومی کارفرما، بدون سایر پوشش‌های احتمالی", "https://www.tamin.ir/News/Item/6635/64/6635.html"),
    ("income_tax_brackets", json.dumps(
        [[400000000, 0], [800000000, 10], [1000000000, 15],
         [1200000000, 20], [1400000000, 25], [None, 30]],
        separators=(",", ":"),
    ), "1405", "1405/01/01", "قانون بودجه سال ۱۴۰۵ کل کشور؛ صفحه قانون با اصلاحات بعدی", "https://laws.tehran.ir/Law/MainLawView/399"),
)
INVENTORY_COST_METHODS = ("fifo", "lifo", "weighted_average")


class VoucherLine(NamedTuple):
    account_code: str
    debit: int
    credit: int
    party_id: int | None = None


class AccountingError(ValueError):
    """Raised when an accounting operation violates its business rules."""


class AccountingBook:
    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL CHECK (
                        category IN ('asset', 'liability', 'equity', 'revenue', 'expense')
                    ),
                    normal_side TEXT NOT NULL CHECK (normal_side IN ('debit', 'credit'))
                );
                CREATE TABLE IF NOT EXISTS vouchers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    description TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fiscal_periods (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'closed')),
                    closing_voucher_id INTEGER REFERENCES vouchers(id),
                    closed_at TEXT,
                    CHECK (start_date <= end_date)
                );
                CREATE TABLE IF NOT EXISTS fiscal_period_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    period_id INTEGER NOT NULL REFERENCES fiscal_periods(id),
                    action TEXT NOT NULL CHECK (action IN ('created', 'closed', 'reopened')),
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS voucher_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voucher_id INTEGER NOT NULL REFERENCES vouchers(id) ON DELETE CASCADE,
                    account_code TEXT NOT NULL REFERENCES accounts(code),
                    party_id INTEGER REFERENCES parties(id),
                    debit INTEGER NOT NULL DEFAULT 0 CHECK (debit >= 0),
                    credit INTEGER NOT NULL DEFAULT 0 CHECK (credit >= 0),
                    CHECK (NOT (debit > 0 AND credit > 0))
                );
                CREATE TABLE IF NOT EXISTS bank_reconciliations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_code TEXT NOT NULL REFERENCES accounts(code),
                    period_start TEXT NOT NULL,
                    statement_date TEXT NOT NULL,
                    opening_balance INTEGER NOT NULL,
                    closing_balance INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'completed')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    completed_at TEXT,
                    UNIQUE (account_code, statement_date)
                );
                CREATE TABLE IF NOT EXISTS bank_statement_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reconciliation_id INTEGER NOT NULL
                        REFERENCES bank_reconciliations(id) ON DELETE CASCADE,
                    transaction_date TEXT NOT NULL,
                    description TEXT NOT NULL,
                    reference TEXT NOT NULL DEFAULT '',
                    amount INTEGER NOT NULL CHECK (amount <> 0),
                    matched_voucher_line_id INTEGER UNIQUE
                        REFERENCES voucher_lines(id)
                );
                CREATE TABLE IF NOT EXISTS parties (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    party_type TEXT NOT NULL CHECK (party_type IN ('customer', 'supplier')),
                    name TEXT NOT NULL,
                    national_code TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    address TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS tax_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    tax_year TEXT NOT NULL,
                    effective_from TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    unit TEXT NOT NULL DEFAULT 'عدد',
                    purchase_price INTEGER NOT NULL DEFAULT 0 CHECK (purchase_price >= 0),
                    sale_price INTEGER NOT NULL DEFAULT 0 CHECK (sale_price >= 0),
                    item_type TEXT NOT NULL DEFAULT 'goods'
                        CHECK (item_type IN ('goods', 'service'))
                );
                CREATE TABLE IF NOT EXISTS stock_movements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    reference TEXT NOT NULL,
                    product_id INTEGER NOT NULL REFERENCES products(id),
                    quantity INTEGER NOT NULL,
                    unit_cost INTEGER NOT NULL DEFAULT 0 CHECK (unit_cost >= 0),
                    movement_type TEXT NOT NULL CHECK (movement_type IN ('purchase', 'sale', 'adjustment'))
                );
                CREATE TABLE IF NOT EXISTS inventory_cost_layers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL REFERENCES products(id),
                    source_movement_id INTEGER REFERENCES stock_movements(id),
                    layer_type TEXT NOT NULL CHECK (
                        layer_type IN ('opening', 'purchase', 'adjustment', 'weighted_average')
                    ),
                    original_quantity INTEGER NOT NULL CHECK (original_quantity >= 0),
                    original_value INTEGER NOT NULL CHECK (original_value >= 0),
                    remaining_quantity INTEGER NOT NULL CHECK (remaining_quantity >= 0),
                    remaining_value INTEGER NOT NULL CHECK (remaining_value >= 0),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS inventory_cost_allocations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stock_movement_id INTEGER NOT NULL REFERENCES stock_movements(id),
                    layer_id INTEGER NOT NULL REFERENCES inventory_cost_layers(id),
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    cost_amount INTEGER NOT NULL CHECK (cost_amount >= 0)
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_type TEXT NOT NULL CHECK (invoice_type IN ('purchase', 'sale')),
                    date TEXT NOT NULL,
                    party_id INTEGER NOT NULL REFERENCES parties(id),
                    description TEXT NOT NULL DEFAULT '',
                    discount_amount INTEGER NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
                    vat_rate_percent TEXT NOT NULL DEFAULT '0',
                    vat_amount INTEGER NOT NULL DEFAULT 0 CHECK (vat_amount >= 0),
                    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'posted')),
                    voucher_id INTEGER REFERENCES vouchers(id)
                );
                CREATE TABLE IF NOT EXISTS invoice_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
                    product_id INTEGER NOT NULL REFERENCES products(id),
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    unit_price INTEGER NOT NULL CHECK (unit_price >= 0)
                );
                CREATE TABLE IF NOT EXISTS invoice_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
                    date TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK (amount > 0),
                    settlement_account_code TEXT NOT NULL REFERENCES accounts(code),
                    voucher_id INTEGER NOT NULL UNIQUE REFERENCES vouchers(id),
                    payment_method TEXT NOT NULL DEFAULT 'cash'
                        CHECK (payment_method IN ('cash', 'check')),
                    check_id INTEGER REFERENCES checks(id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS invoice_returns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
                    date TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    discount_amount INTEGER NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
                    vat_amount INTEGER NOT NULL DEFAULT 0 CHECK (vat_amount >= 0),
                    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'posted')),
                    voucher_id INTEGER REFERENCES vouchers(id)
                );
                CREATE TABLE IF NOT EXISTS invoice_return_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    return_id INTEGER NOT NULL REFERENCES invoice_returns(id) ON DELETE CASCADE,
                    invoice_line_id INTEGER NOT NULL REFERENCES invoice_lines(id),
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    unit_price INTEGER NOT NULL CHECK (unit_price >= 0)
                );
                CREATE TABLE IF NOT EXISTS invoice_return_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    return_id INTEGER NOT NULL REFERENCES invoice_returns(id),
                    date TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK (amount > 0),
                    settlement_account_code TEXT NOT NULL REFERENCES accounts(code),
                    voucher_id INTEGER NOT NULL UNIQUE REFERENCES vouchers(id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL CHECK (direction IN ('received', 'issued')),
                    party_id INTEGER NOT NULL REFERENCES parties(id),
                    invoice_id INTEGER REFERENCES invoices(id),
                    check_number TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK (amount > 0),
                    bank_name TEXT NOT NULL DEFAULT '',
                    bank_account_code TEXT NOT NULL DEFAULT '1002'
                        REFERENCES accounts(code),
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'deposited', 'paid', 'returned', 'cancelled')),
                    description TEXT NOT NULL DEFAULT '',
                    registration_voucher_id INTEGER REFERENCES vouchers(id),
                    settlement_voucher_id INTEGER REFERENCES vouchers(id),
                    settled_date TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (direction, check_number)
                );
                """
            )
            voucher_line_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(voucher_lines)")
            }
            if "party_id" not in voucher_line_columns:
                connection.execute(
                    "ALTER TABLE voucher_lines ADD COLUMN party_id INTEGER REFERENCES parties(id)"
                )
            invoice_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(invoices)")
            }
            invoice_migrations = (
                ("discount_amount", "INTEGER NOT NULL DEFAULT 0 CHECK (discount_amount >= 0)"),
                ("vat_rate_percent", "TEXT NOT NULL DEFAULT '0'"),
                ("vat_amount", "INTEGER NOT NULL DEFAULT 0 CHECK (vat_amount >= 0)"),
            )
            for column, definition in invoice_migrations:
                if column not in invoice_columns:
                    connection.execute(
                        f"ALTER TABLE invoices ADD COLUMN {column} {definition}"
                    )
            check_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(checks)")
            }
            if "invoice_id" not in check_columns:
                connection.execute(
                    "ALTER TABLE checks ADD COLUMN invoice_id INTEGER REFERENCES invoices(id)"
                )
            payment_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(invoice_payments)")
            }
            if "payment_method" not in payment_columns:
                connection.execute(
                    """
                    ALTER TABLE invoice_payments ADD COLUMN payment_method TEXT
                    NOT NULL DEFAULT 'cash'
                    """
                )
            if "check_id" not in payment_columns:
                connection.execute(
                    "ALTER TABLE invoice_payments ADD COLUMN check_id INTEGER REFERENCES checks(id)"
                )
            product_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(products)")
            }
            if "item_type" not in product_columns:
                connection.execute(
                    """
                    ALTER TABLE products ADD COLUMN item_type TEXT NOT NULL
                    DEFAULT 'goods' CHECK (item_type IN ('goods', 'service'))
                    """
                )
            connection.executemany(
                """
                INSERT OR IGNORE INTO accounts (code, name, category, normal_side)
                VALUES (?, ?, ?, ?)
                """,
                DEFAULT_ACCOUNTS,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO tax_settings
                (setting_key, setting_value, tax_year, effective_from, source_name, source_url)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                DEFAULT_TAX_SETTINGS,
            )
            connection.execute(
                """
                UPDATE tax_settings
                SET source_url=?, updated_at=CURRENT_TIMESTAMP
                WHERE source_url=?
                """,
                (VAT_SOURCE_URL, LEGACY_VAT_SOURCE_URL),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO app_settings (setting_key, setting_value)
                VALUES ('inventory_cost_method', 'weighted_average')
                """
            )
            self._seed_legacy_inventory_layers(connection)

    def _seed_legacy_inventory_layers(self, connection: sqlite3.Connection) -> None:
        rows = connection.execute(
            """
            SELECT p.id AS product_id, p.purchase_price,
                   COALESCE(SUM(CASE WHEN s.movement_type IN ('purchase', 'adjustment')
                                     THEN s.quantity
                                     WHEN s.movement_type='sale' THEN -s.quantity
                                     ELSE 0 END), 0) AS quantity
            FROM products p
            LEFT JOIN stock_movements s ON s.product_id=p.id
            GROUP BY p.id
            """
        ).fetchall()
        for row in rows:
            has_layers = connection.execute(
                "SELECT 1 FROM inventory_cost_layers WHERE product_id=? LIMIT 1",
                (row["product_id"],),
            ).fetchone()
            if has_layers or row["quantity"] <= 0:
                continue
            value = row["quantity"] * row["purchase_price"]
            connection.execute(
                """
                INSERT INTO inventory_cost_layers
                (product_id, layer_type, original_quantity, original_value,
                 remaining_quantity, remaining_value)
                VALUES (?, 'opening', ?, ?, ?, ?)
                """,
                (row["product_id"], row["quantity"], value, row["quantity"], value),
            )

    def backup_to(self, destination: str | Path) -> None:
        target = Path(destination)
        if target.resolve() == Path(self.database_path).resolve():
            raise AccountingError("مسیر پشتیبان نباید با فایل اصلی پایگاه داده یکسان باشد.")
        target.parent.mkdir(parents=True, exist_ok=True)
        source_connection = self._connect()
        backup_connection = sqlite3.connect(str(target))
        try:
            source_connection.backup(backup_connection)
        except sqlite3.Error as error:
            raise AccountingError(f"تهیهٔ نسخهٔ پشتیبان انجام نشد: {error}") from error
        finally:
            backup_connection.close()
            source_connection.close()

    def accounts(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT code, name, category, normal_side FROM accounts ORDER BY code"
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _validate_jalali_date(date: str, field_name: str) -> None:
        if not JALALI_DATE.fullmatch(date):
            raise AccountingError(f"{field_name} را به شکل سال/ماه/روز وارد کنید.")
        year, month, day = (int(part) for part in date.split("/"))
        max_day = 31 if month <= 6 else 30
        if year < 1 or not 1 <= month <= 12 or not 1 <= day <= max_day:
            raise AccountingError(f"{field_name} شمسی معتبر نیست.")

    def create_bank_reconciliation(
        self,
        account_code: str,
        period_start: str,
        statement_date: str,
        opening_balance: int,
        closing_balance: int,
    ) -> int:
        self._validate_jalali_date(period_start, "تاریخ شروع دوره")
        self._validate_jalali_date(statement_date, "تاریخ صورت‌حساب")
        if period_start >= statement_date:
            raise AccountingError("تاریخ شروع دوره باید پیش از تاریخ صورت‌حساب باشد.")
        if not account_code:
            raise AccountingError("حساب بانکی و مانده‌های صورت‌حساب معتبر نیستند.")
        with self._connection() as connection:
            closed_period = connection.execute(
                """
                SELECT name FROM fiscal_periods
                WHERE status='closed'
                  AND start_date < ?
                  AND end_date >= ?
                LIMIT 1
                """,
                (statement_date, period_start),
            ).fetchone()
            if closed_period:
                raise AccountingError(
                    f"بازهٔ مغایرت‌گیری با سال مالی بسته‌شدهٔ «{closed_period['name']}» تداخل دارد."
                )
            account = connection.execute(
                "SELECT category, name FROM accounts WHERE code=?", (account_code,)
            ).fetchone()
            if (
                account is None
                or account["category"] != "asset"
                or not (account_code.startswith("1002") or "بانک" in account["name"])
            ):
                raise AccountingError("یک سرفصل بانکی از گروه دارایی انتخاب کنید.")
            overlap = connection.execute(
                """
                SELECT 1 FROM bank_reconciliations
                WHERE account_code=?
                  AND period_start < ?
                  AND statement_date > ?
                LIMIT 1
                """,
                (account_code, statement_date, period_start),
            ).fetchone()
            if overlap:
                raise AccountingError("بازهٔ این صورت‌حساب با مغایرت‌گیری دیگری هم‌پوشانی دارد.")
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO bank_reconciliations
                    (account_code, period_start, statement_date,
                     opening_balance, closing_balance)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        account_code, period_start, statement_date,
                        opening_balance, closing_balance,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError(
                    "برای این حساب و تاریخ، مغایرت‌گیری قبلاً ساخته شده است."
                ) from error
            return int(cursor.lastrowid)

    def bank_reconciliations(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT r.*, a.name AS account_name
                FROM bank_reconciliations r
                JOIN accounts a ON a.code=r.account_code
                ORDER BY r.statement_date DESC, r.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def bank_reconciliation(self, reconciliation_id: int) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
        if row is None:
            raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
        return dict(row)

    def add_bank_statement_line(
        self,
        reconciliation_id: int,
        transaction_date: str,
        description: str,
        amount: int,
        reference: str = "",
    ) -> int:
        self._validate_jalali_date(transaction_date, "تاریخ تراکنش")
        if not description.strip() or amount == 0:
            raise AccountingError("شرح و مبلغ غیرصفر تراکنش بانکی الزامی است.")
        with self._connection() as connection:
            reconciliation = connection.execute(
                "SELECT * FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
            if reconciliation is None:
                raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
            if reconciliation["status"] != "open":
                raise AccountingError("مغایرت‌گیری نهایی‌شده قابل تغییر نیست.")
            self._ensure_fiscal_date_open(connection, transaction_date)
            if not (
                reconciliation["period_start"] < transaction_date
                <= reconciliation["statement_date"]
            ):
                raise AccountingError("تاریخ تراکنش خارج از بازهٔ صورت‌حساب است.")
            cursor = connection.execute(
                """
                INSERT INTO bank_statement_lines
                (reconciliation_id, transaction_date, description, reference, amount)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    reconciliation_id, transaction_date, description.strip(),
                    reference.strip(), amount,
                ),
            )
            return int(cursor.lastrowid)

    def bank_statement_lines(self, reconciliation_id: int) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM bank_statement_lines
                WHERE reconciliation_id=?
                ORDER BY transaction_date, id
                """,
                (reconciliation_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def bank_book_lines(self, reconciliation_id: int) -> list[dict]:
        reconciliation = self.bank_reconciliation(reconciliation_id)
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT vl.id AS voucher_line_id, v.id AS voucher_id,
                       v.date, v.description, vl.debit, vl.credit,
                       vl.debit - vl.credit AS amount,
                       bsl.id AS matched_statement_line_id
                FROM voucher_lines vl
                JOIN vouchers v ON v.id=vl.voucher_id
                LEFT JOIN bank_statement_lines bsl
                    ON bsl.matched_voucher_line_id=vl.id
                   AND bsl.reconciliation_id=?
                WHERE vl.account_code=?
                  AND v.date > ? AND v.date <= ?
                ORDER BY v.date, v.id, vl.id
                """,
                (
                    reconciliation_id, reconciliation["account_code"],
                    reconciliation["period_start"], reconciliation["statement_date"],
                ),
            ).fetchall()
        return [dict(row) for row in rows]

    def bank_ledger_balance(self, reconciliation_id: int) -> int:
        reconciliation = self.bank_reconciliation(reconciliation_id)
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT COALESCE(SUM(vl.debit-vl.credit), 0) AS balance
                FROM voucher_lines vl
                JOIN vouchers v ON v.id=vl.voucher_id
                WHERE vl.account_code=? AND v.date <= ?
                """,
                (reconciliation["account_code"], reconciliation["statement_date"]),
            ).fetchone()
        return int(row["balance"])

    def match_bank_statement_line(
        self,
        reconciliation_id: int,
        statement_line_id: int,
        voucher_line_id: int,
    ) -> None:
        with self._connection() as connection:
            reconciliation = connection.execute(
                "SELECT * FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
            if reconciliation is None:
                raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
            if reconciliation["status"] != "open":
                raise AccountingError("مغایرت‌گیری نهایی‌شده قابل تغییر نیست.")
            statement_line = connection.execute(
                """
                SELECT * FROM bank_statement_lines
                WHERE id=? AND reconciliation_id=?
                """,
                (statement_line_id, reconciliation_id),
            ).fetchone()
            if statement_line is None:
                raise AccountingError("ردیف صورت‌حساب بانکی یافت نشد.")
            if statement_line["matched_voucher_line_id"] is not None:
                raise AccountingError("این ردیف بانکی قبلاً تطبیق داده شده است.")
            voucher_line = connection.execute(
                """
                SELECT vl.id, vl.account_code, vl.debit-vl.credit AS amount,
                       v.date
                FROM voucher_lines vl
                JOIN vouchers v ON v.id=vl.voucher_id
                WHERE vl.id=?
                """,
                (voucher_line_id,),
            ).fetchone()
            if voucher_line is None:
                raise AccountingError("سطر سند انتخاب‌شده یافت نشد.")
            if (
                voucher_line["account_code"] != reconciliation["account_code"]
                or not (
                    reconciliation["period_start"] < voucher_line["date"]
                    <= reconciliation["statement_date"]
                )
            ):
                raise AccountingError("حساب یا تاریخ سطر سند با دورهٔ مغایرت‌گیری سازگار نیست.")
            if voucher_line["amount"] != statement_line["amount"]:
                raise AccountingError("مبلغ یا جهت بدهکار/بستانکار دو ردیف برابر نیست.")
            try:
                connection.execute(
                    """
                    UPDATE bank_statement_lines
                    SET matched_voucher_line_id=?
                    WHERE id=?
                    """,
                    (voucher_line_id, statement_line_id),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError("این سطر سند قبلاً با ردیف بانکی دیگری تطبیق داده شده است.") from error

    def unmatch_bank_statement_line(
        self, reconciliation_id: int, statement_line_id: int
    ) -> None:
        with self._connection() as connection:
            reconciliation = connection.execute(
                "SELECT status FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
            if reconciliation is None:
                raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
            if reconciliation["status"] != "open":
                raise AccountingError("مغایرت‌گیری نهایی‌شده قابل تغییر نیست.")
            cursor = connection.execute(
                """
                UPDATE bank_statement_lines
                SET matched_voucher_line_id=NULL
                WHERE id=? AND reconciliation_id=?
                  AND matched_voucher_line_id IS NOT NULL
                """,
                (statement_line_id, reconciliation_id),
            )
            if cursor.rowcount == 0:
                raise AccountingError("ردیف بانکی تطبیق‌شده‌ای برای لغو پیدا نشد.")

    def delete_bank_statement_line(
        self, reconciliation_id: int, statement_line_id: int
    ) -> None:
        with self._connection() as connection:
            reconciliation = connection.execute(
                "SELECT status FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
            if reconciliation is None:
                raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
            if reconciliation["status"] != "open":
                raise AccountingError("مغایرت‌گیری نهایی‌شده قابل تغییر نیست.")
            cursor = connection.execute(
                """
                DELETE FROM bank_statement_lines
                WHERE id=? AND reconciliation_id=?
                  AND matched_voucher_line_id IS NULL
                """,
                (statement_line_id, reconciliation_id),
            )
            if cursor.rowcount == 0:
                raise AccountingError(
                    "فقط ردیف بانکیِ بدون تطبیق را می‌توان حذف کرد."
                )

    def complete_bank_reconciliation(self, reconciliation_id: int) -> None:
        with self._connection() as connection:
            reconciliation = connection.execute(
                "SELECT * FROM bank_reconciliations WHERE id=?",
                (reconciliation_id,),
            ).fetchone()
            if reconciliation is None:
                raise AccountingError("مغایرت‌گیری بانکی یافت نشد.")
            if reconciliation["status"] != "open":
                raise AccountingError("این مغایرت‌گیری قبلاً نهایی شده است.")
            statement_lines = connection.execute(
                """
                SELECT COUNT(*) AS count,
                       COALESCE(SUM(amount), 0) AS movement_total,
                       SUM(CASE WHEN matched_voucher_line_id IS NULL THEN 1 ELSE 0 END)
                           AS unmatched_count
                FROM bank_statement_lines WHERE reconciliation_id=?
                """,
                (reconciliation_id,),
            ).fetchone()
            calculated_closing = (
                reconciliation["opening_balance"] + statement_lines["movement_total"]
            )
            if calculated_closing != reconciliation["closing_balance"]:
                raise AccountingError(
                    "ماندهٔ پایانی با ماندهٔ آغازین به‌علاوهٔ گردش‌های واردشده برابر نیست."
                )
            if statement_lines["unmatched_count"]:
                raise AccountingError(
                    "تا زمانی که همهٔ تراکنش‌های صورت‌حساب با سطرهای دفتر تطبیق نیافته‌اند، "
                    "نهایی‌سازی ممکن نیست."
                )
            ledger_closing_balance = connection.execute(
                """
                SELECT COALESCE(SUM(vl.debit-vl.credit), 0) AS balance
                FROM voucher_lines vl
                JOIN vouchers v ON v.id=vl.voucher_id
                WHERE vl.account_code=? AND v.date <= ?
                """,
                (reconciliation["account_code"], reconciliation["statement_date"]),
            ).fetchone()["balance"]
            unmatched_book_amount = connection.execute(
                """
                SELECT COALESCE(SUM(vl.debit-vl.credit), 0) AS amount
                FROM voucher_lines vl
                JOIN vouchers v ON v.id=vl.voucher_id
                WHERE vl.account_code=?
                  AND v.date > ? AND v.date <= ?
                  AND NOT EXISTS (
                      SELECT 1 FROM bank_statement_lines bsl
                      WHERE bsl.matched_voucher_line_id=vl.id
                  )
                """,
                (
                    reconciliation["account_code"],
                    reconciliation["period_start"],
                    reconciliation["statement_date"],
                ),
            ).fetchone()["amount"]
            adjusted_book_balance = ledger_closing_balance - unmatched_book_amount
            if adjusted_book_balance != reconciliation["closing_balance"]:
                raise AccountingError(
                    "ماندهٔ تعدیل‌شدهٔ دفتر با ماندهٔ پایانی بانک برابر نیست؛ "
                    "ماندهٔ آغازین، ثبت‌های بانکی و اقلام در راه را بررسی کنید."
                )
            connection.execute(
                """
                UPDATE bank_reconciliations
                SET status='completed', completed_at=CURRENT_TIMESTAMP
                WHERE id=?
                """,
                (reconciliation_id,),
            )

    def create_voucher(
        self, date: str, description: str, lines: Iterable[VoucherLine]
    ) -> int:
        with self._connection() as connection:
            return self._create_voucher(connection, date, description, lines)

    def _create_voucher(
        self, connection: sqlite3.Connection, date: str,
        description: str, lines: Iterable[VoucherLine],
    ) -> int:
        if not JALALI_DATE.fullmatch(date):
            raise AccountingError("تاریخ را به شکل سال/ماه/روز وارد کنید؛ مانند ۱۴۰۵/۰۱/۱۵.")
        year, month, day = (int(part) for part in date.split("/"))
        max_day = 31 if month <= 6 else 30
        if year < 1 or not 1 <= month <= 12 or not 1 <= day <= max_day:
            raise AccountingError("تاریخ شمسی واردشده معتبر نیست.")
        if not description.strip():
            raise AccountingError("شرح سند را وارد کنید.")
        self._ensure_fiscal_date_open(connection, date)

        normalized_lines = list(lines)
        if len(normalized_lines) < 2:
            raise AccountingError("هر سند باید دست‌کم دو سطر داشته باشد.")
        if any(
            not line.account_code
            or line.debit < 0
            or line.credit < 0
            or (line.debit and line.credit)
            or not (line.debit or line.credit)
            for line in normalized_lines
        ):
            raise AccountingError("هر سطر باید فقط مبلغ بدهکار یا بستانکارِ مثبت داشته باشد.")
        debit_total = sum(line.debit for line in normalized_lines)
        credit_total = sum(line.credit for line in normalized_lines)
        if debit_total == 0 or debit_total != credit_total:
            raise AccountingError("جمع بدهکار و بستانکار باید برابر و بیشتر از صفر باشد.")

        valid_codes = {
            row["code"]
            for row in connection.execute("SELECT code FROM accounts").fetchall()
        }
        if any(line.account_code not in valid_codes for line in normalized_lines):
            raise AccountingError("یکی از کدهای حساب انتخاب‌شده معتبر نیست.")
        valid_party_ids = {
            row["id"] for row in connection.execute("SELECT id FROM parties")
        }
        if any(
            line.party_id is not None and line.party_id not in valid_party_ids
            for line in normalized_lines
        ):
            raise AccountingError("یکی از طرف‌حساب‌های انتخاب‌شده معتبر نیست.")
        cursor = connection.execute(
            "INSERT INTO vouchers (date, description) VALUES (?, ?)",
            (date, description.strip()),
        )
        voucher_id = cursor.lastrowid
        connection.executemany(
            """
            INSERT INTO voucher_lines
            (voucher_id, account_code, debit, credit, party_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (voucher_id, line.account_code, line.debit, line.credit, line.party_id)
                for line in normalized_lines
            ],
        )
        return int(voucher_id)

    @staticmethod
    def _ensure_fiscal_date_open(
        connection: sqlite3.Connection, transaction_date: str
    ) -> None:
        period = connection.execute(
            """
            SELECT name FROM fiscal_periods
            WHERE status='closed'
              AND start_date <= ?
              AND end_date >= ?
            LIMIT 1
            """,
            (transaction_date, transaction_date),
        ).fetchone()
        if period:
            raise AccountingError(
                f"سال مالی «{period['name']}» بسته است؛ برای ثبت یا حذف عملیات این تاریخ، "
                "ابتدا سال مالی را بازگشایی کنید."
            )

    def fiscal_periods(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT id, name, start_date, end_date, status,
                       closing_voucher_id, closed_at
                FROM fiscal_periods
                ORDER BY start_date DESC, id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def create_fiscal_period(
        self, name: str, start_date: str, end_date: str
    ) -> int:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise AccountingError("نام سال مالی را وارد کنید.")
        self._validate_report_period(start_date, end_date)
        with self._connection() as connection:
            overlap = connection.execute(
                """
                SELECT name FROM fiscal_periods
                WHERE start_date <= ? AND end_date >= ?
                LIMIT 1
                """,
                (end_date, start_date),
            ).fetchone()
            if overlap:
                raise AccountingError(
                    f"بازهٔ واردشده با سال مالی «{overlap['name']}» هم‌پوشانی دارد."
                )
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO fiscal_periods (name, start_date, end_date)
                    VALUES (?, ?, ?)
                    """,
                    (cleaned_name, start_date, end_date),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError("نام سال مالی تکراری است.") from error
            period_id = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO fiscal_period_events (period_id, action, details)
                VALUES (?, 'created', ?)
                """,
                (period_id, f"{start_date} تا {end_date}"),
            )
            return period_id

    def close_fiscal_period(self, period_id: int) -> int | None:
        with self._connection() as connection:
            period = connection.execute(
                "SELECT * FROM fiscal_periods WHERE id=?", (period_id,)
            ).fetchone()
            if period is None:
                raise AccountingError("سال مالی انتخاب‌شده یافت نشد.")
            if period["status"] != "open":
                raise AccountingError("این سال مالی قبلاً بسته شده است.")
            earlier_open_period = connection.execute(
                """
                SELECT name FROM fiscal_periods
                WHERE status='open' AND end_date < ?
                ORDER BY end_date LIMIT 1
                """,
                (period["start_date"],),
            ).fetchone()
            if earlier_open_period:
                raise AccountingError(
                    f"ابتدا سال مالی قدیمی‌تر «{earlier_open_period['name']}» را ببندید."
                )
            if connection.execute(
                """
                SELECT 1 FROM invoices
                WHERE status='draft' AND date BETWEEN ? AND ? LIMIT 1
                """,
                (period["start_date"], period["end_date"]),
            ).fetchone():
                raise AccountingError(
                    "در این دوره پیش‌نویس فاکتور وجود دارد؛ ابتدا آن را ثبت یا حذف کنید."
                )
            if connection.execute(
                """
                SELECT 1 FROM invoice_returns
                WHERE status='draft' AND date BETWEEN ? AND ? LIMIT 1
                """,
                (period["start_date"], period["end_date"]),
            ).fetchone():
                raise AccountingError(
                    "در این دوره پیش‌نویس برگشت فاکتور وجود دارد؛ ابتدا آن را ثبت یا حذف کنید."
                )
            if connection.execute(
                """
                SELECT 1 FROM bank_reconciliations
                WHERE status='open'
                  AND period_start < ?
                  AND statement_date >= ?
                LIMIT 1
                """,
                (period["end_date"], period["start_date"]),
            ).fetchone():
                raise AccountingError(
                    "مغایرت‌گیری بانکی باز با این دوره تداخل دارد؛ ابتدا آن را نهایی کنید."
                )

            balances = connection.execute(
                """
                SELECT a.code, a.name, a.category,
                       COALESCE(SUM(l.debit-l.credit), 0) AS balance
                FROM accounts a
                JOIN voucher_lines l ON l.account_code=a.code
                JOIN vouchers v ON v.id=l.voucher_id
                WHERE a.category IN ('revenue', 'expense')
                  AND v.date <= ?
                GROUP BY a.code, a.name, a.category
                HAVING SUM(l.debit-l.credit) <> 0
                ORDER BY a.code
                """,
                (period["end_date"],),
            ).fetchall()
            closing_lines = []
            net_income = 0
            for account in balances:
                balance = int(account["balance"])
                closing_lines.append(
                    VoucherLine(
                        account["code"],
                        max(-balance, 0),
                        max(balance, 0),
                    )
                )
                net_income -= balance

            closing_voucher_id = None
            if closing_lines:
                retained_earnings = connection.execute(
                    "SELECT code FROM accounts WHERE code='3101'"
                ).fetchone()
                if retained_earnings is None:
                    raise AccountingError(
                        "سرفصل سود و زیان انباشته (۳۱۰۱) برای بستن سال مالی وجود ندارد."
                    )
                if net_income:
                    closing_lines.append(
                        VoucherLine(
                            "3101",
                            max(-net_income, 0),
                            max(net_income, 0),
                        )
                    )
                closing_voucher_id = self._create_voucher(
                    connection,
                    period["end_date"],
                    f"سند بستن سال مالی {period['name']}",
                    closing_lines,
                )
            connection.execute(
                """
                UPDATE fiscal_periods
                SET status='closed', closing_voucher_id=?, closed_at=CURRENT_TIMESTAMP
                WHERE id=?
                """,
                (closing_voucher_id, period_id),
            )
            connection.execute(
                """
                INSERT INTO fiscal_period_events (period_id, action, details)
                VALUES (?, 'closed', ?)
                """,
                (
                    period_id,
                    f"سند بستن: {closing_voucher_id or 'بدون گردش درآمد/هزینه'}",
                ),
            )
            return closing_voucher_id

    def reopen_fiscal_period(self, period_id: int) -> None:
        with self._connection() as connection:
            period = connection.execute(
                "SELECT * FROM fiscal_periods WHERE id=?", (period_id,)
            ).fetchone()
            if period is None:
                raise AccountingError("سال مالی انتخاب‌شده یافت نشد.")
            if period["status"] != "closed":
                raise AccountingError("این سال مالی بسته نیست.")
            later_closed_period = connection.execute(
                """
                SELECT name FROM fiscal_periods
                WHERE status='closed' AND start_date > ?
                ORDER BY start_date LIMIT 1
                """,
                (period["end_date"],),
            ).fetchone()
            if later_closed_period:
                raise AccountingError(
                    f"ابتدا سال مالی بعدی «{later_closed_period['name']}» را بازگشایی کنید."
                )
            connection.execute(
                """
                INSERT INTO fiscal_period_events (period_id, action, details)
                VALUES (?, 'reopened', ?)
                """,
                (
                    period_id,
                    f"سند بستن حذف شد: {period['closing_voucher_id'] or 'نداشت'}",
                ),
            )
            connection.execute(
                """
                UPDATE fiscal_periods
                SET status='open', closing_voucher_id=NULL, closed_at=NULL
                WHERE id=?
                """,
                (period_id,),
            )
            if period["closing_voucher_id"] is not None:
                connection.execute(
                    "DELETE FROM vouchers WHERE id=?",
                    (period["closing_voucher_id"],),
                )

    def tax_settings(self) -> dict[str, dict[str, str]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM tax_settings ORDER BY setting_key"
            ).fetchall()
        return {row["setting_key"]: dict(row) for row in rows}

    def inventory_cost_method(self) -> str:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
            ).fetchone()
        return row["setting_value"]

    def set_inventory_cost_method(self, method: str) -> None:
        if method not in INVENTORY_COST_METHODS:
            raise AccountingError("روش ارزیابی موجودی معتبر نیست.")
        with self._connection() as connection:
            current = connection.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
            ).fetchone()["setting_value"]
            if current == method:
                return
            products = connection.execute(
                "SELECT id FROM products ORDER BY id"
            ).fetchall()
            layer_type = "weighted_average" if method == "weighted_average" else "opening"
            for product in products:
                totals = connection.execute(
                    """
                    SELECT COALESCE(SUM(remaining_quantity), 0) AS quantity,
                           COALESCE(SUM(remaining_value), 0) AS value
                    FROM inventory_cost_layers WHERE product_id=?
                    """,
                    (product["id"],),
                ).fetchone()
                connection.execute(
                    """
                    UPDATE inventory_cost_layers
                    SET remaining_quantity=0, remaining_value=0
                    WHERE product_id=? AND remaining_quantity > 0
                    """,
                    (product["id"],),
                )
                if totals["quantity"] > 0:
                    self._add_inventory_cost_layer(
                        connection,
                        product["id"],
                        None,
                        layer_type,
                        totals["quantity"],
                        totals["value"],
                    )
            connection.execute(
                """
                UPDATE app_settings
                SET setting_value=?, updated_at=CURRENT_TIMESTAMP
                WHERE setting_key='inventory_cost_method'
                """,
                (method,),
            )

    @staticmethod
    def _round_ratio(numerator: int, denominator: int) -> int:
        if denominator <= 0:
            raise AccountingError("مبنای محاسبهٔ بهای موجودی معتبر نیست.")
        return (numerator + denominator // 2) // denominator

    @staticmethod
    def _add_inventory_cost_layer(
        connection: sqlite3.Connection,
        product_id: int,
        source_movement_id: int | None,
        layer_type: str,
        quantity: int,
        value: int,
    ) -> int:
        cursor = connection.execute(
            """
            INSERT INTO inventory_cost_layers
            (product_id, source_movement_id, layer_type, original_quantity,
             original_value, remaining_quantity, remaining_value)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                product_id, source_movement_id, layer_type,
                quantity, value, quantity, value,
            ),
        )
        return int(cursor.lastrowid)

    def _merge_weighted_average_layers(
        self, connection: sqlite3.Connection, product_id: int,
    ) -> None:
        totals = connection.execute(
            """
            SELECT COALESCE(SUM(remaining_quantity), 0) AS quantity,
                   COALESCE(SUM(remaining_value), 0) AS value
            FROM inventory_cost_layers WHERE product_id=?
            """,
            (product_id,),
        ).fetchone()
        connection.execute(
            """
            UPDATE inventory_cost_layers
            SET remaining_quantity=0, remaining_value=0
            WHERE product_id=? AND remaining_quantity > 0
            """,
            (product_id,),
        )
        if totals["quantity"] > 0:
            self._add_inventory_cost_layer(
                connection, product_id, None,
                "weighted_average", totals["quantity"], totals["value"],
            )

    def _consume_inventory_cost(
        self,
        connection: sqlite3.Connection,
        product_id: int,
        quantity: int,
        stock_movement_id: int,
        method: str,
    ) -> int:
        layers = connection.execute(
            """
            SELECT id, remaining_quantity, remaining_value
            FROM inventory_cost_layers
            WHERE product_id=? AND remaining_quantity > 0
            ORDER BY id
            """,
            (product_id,),
        ).fetchall()
        available = sum(layer["remaining_quantity"] for layer in layers)
        if available < quantity:
            raise AccountingError("لایه‌های بهای موجودی برای این خروج کافی نیستند.")

        if method == "weighted_average" and len(layers) > 1:
            self._merge_weighted_average_layers(connection, product_id)
            layers = connection.execute(
                """
                SELECT id, remaining_quantity, remaining_value
                FROM inventory_cost_layers
                WHERE product_id=? AND remaining_quantity > 0
                ORDER BY id
                """,
                (product_id,),
            ).fetchall()

        if method == "lifo":
            layers = list(reversed(layers))

        left = quantity
        total_cost = 0
        for layer in layers:
            if left == 0:
                break
            taken = min(left, layer["remaining_quantity"])
            if method == "weighted_average":
                cost = self._round_ratio(
                    layer["remaining_value"] * taken,
                    layer["remaining_quantity"],
                )
            else:
                cost = (
                    layer["remaining_value"]
                    if taken == layer["remaining_quantity"]
                    else self._round_ratio(
                        layer["remaining_value"] * taken,
                        layer["remaining_quantity"],
                    )
                )
            connection.execute(
                """
                UPDATE inventory_cost_layers
                SET remaining_quantity=remaining_quantity-?,
                    remaining_value=remaining_value-?
                WHERE id=?
                """,
                (taken, cost, layer["id"]),
            )
            connection.execute(
                """
                INSERT INTO inventory_cost_allocations
                (stock_movement_id, layer_id, quantity, cost_amount)
                VALUES (?, ?, ?, ?)
                """,
                (stock_movement_id, layer["id"], taken, cost),
            )
            left -= taken
            total_cost += cost
        return total_cost

    def update_tax_setting(
        self, setting_key: str, setting_value: str, tax_year: str,
        effective_from: str, source_name: str, source_url: str,
    ) -> None:
        self.update_tax_settings(
            {setting_key: setting_value}, tax_year, effective_from,
            source_name, source_url,
        )

    def update_tax_settings(
        self, settings: dict[str, str], tax_year: str, effective_from: str,
        source_name: str, source_url: str,
        source_by_key: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        valid_keys = {setting[0] for setting in DEFAULT_TAX_SETTINGS}
        if not settings or any(key not in valid_keys for key in settings):
            raise AccountingError("کلید تنظیم مالیاتی ناشناخته است.")
        if source_by_key and any(key not in settings for key in source_by_key):
            raise AccountingError("مأخذ به کلید تنظیم نامعتبر متصل شده است.")
        date_match = JALALI_DATE.fullmatch(effective_from)
        if not tax_year.isdigit() or not date_match:
            raise AccountingError("سال مالیاتی یا تاریخ اثر معتبر نیست.")
        year, month, day = (int(part) for part in date_match.groups())
        if year < 1 or not 1 <= month <= 12 or not 1 <= day <= (31 if month <= 6 else 30):
            raise AccountingError("تاریخ اثر معتبر نیست.")
        if not source_name.strip() or not source_url.strip():
            raise AccountingError("نام و نشانی مأخذ باید مشخص باشد.")
        with self._connection() as connection:
            for key, setting_value in settings.items():
                setting_source = (source_by_key or {}).get(
                    key, (source_name, source_url)
                )
                if not all(value.strip() for value in setting_source):
                    raise AccountingError("نام و نشانی مأخذ باید مشخص باشد.")
                connection.execute(
                    """
                    UPDATE tax_settings
                    SET setting_value=?, tax_year=?, effective_from=?,
                        source_name=?, source_url=?, updated_at=CURRENT_TIMESTAMP
                    WHERE setting_key=?
                    """,
                    (
                        setting_value.strip(), tax_year, effective_from,
                        setting_source[0].strip(), setting_source[1].strip(), key,
                    ),
                )

    def add_party(
        self, party_type: str, name: str, national_code: str = "",
        phone: str = "", address: str = ""
    ) -> int:
        if party_type not in ("customer", "supplier"):
            raise AccountingError("نوع طرف حساب معتبر نیست.")
        if not name.strip():
            raise AccountingError("نام طرف حساب الزامی است.")
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO parties (party_type, name, national_code, phone, address)
                VALUES (?, ?, ?, ?, ?)
                """,
                (party_type, name.strip(), national_code.strip(), phone.strip(), address.strip()),
            )
            return int(cursor.lastrowid)

    def parties(self, party_type: str | None = None) -> list[dict]:
        with self._connection() as connection:
            if party_type:
                rows = connection.execute(
                    "SELECT * FROM parties WHERE party_type=? ORDER BY name",
                    (party_type,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM parties ORDER BY party_type, name"
                ).fetchall()
        return [dict(row) for row in rows]

    def register_check(
        self,
        direction: str,
        party_id: int,
        check_number: str,
        due_date: str,
        amount: int,
        bank_name: str = "",
        bank_account_code: str = "1002",
        description: str = "",
        invoice_id: int | None = None,
    ) -> int:
        if direction not in ("received", "issued"):
            raise AccountingError("جهت چک باید دریافتی یا پرداختی باشد.")
        if not check_number.strip():
            raise AccountingError("شمارهٔ چک الزامی است.")
        self._validate_jalali_date(due_date, "تاریخ سررسید")
        if amount <= 0:
            raise AccountingError("مبلغ چک باید بزرگ‌تر از صفر باشد.")
        with self._connection() as connection:
            party = connection.execute(
                "SELECT party_type, name FROM parties WHERE id=?", (party_id,)
            ).fetchone()
            if party is None:
                raise AccountingError("طرف حساب انتخاب‌شده یافت نشد.")
            expected_party_type = "customer" if direction == "received" else "supplier"
            if party["party_type"] != expected_party_type:
                party_label = "مشتری" if direction == "received" else "فروشنده"
                raise AccountingError(f"برای این چک یک طرف حساب از نوع «{party_label}» انتخاب کنید.")
            bank_account = connection.execute(
                "SELECT category, name FROM accounts WHERE code=?",
                (bank_account_code,),
            ).fetchone()
            if (
                bank_account is None
                or bank_account["category"] != "asset"
                or not (
                    bank_account_code.startswith("1002")
                    or "بانک" in bank_account["name"]
                )
            ):
                raise AccountingError("سرفصل حساب بانکی معتبر نیست.")
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO checks
                    (direction, party_id, invoice_id, check_number, due_date, amount,
                     bank_name, bank_account_code, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        direction, party_id, invoice_id, check_number.strip(), due_date, amount,
                        bank_name.strip(), bank_account_code, description.strip(),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError("این شماره چک قبلاً برای همین جهت ثبت شده است.") from error
            check_id = int(cursor.lastrowid)
            if direction == "received":
                voucher_lines = [
                    VoucherLine("1005", amount, 0, party_id),
                    VoucherLine("1101", 0, amount, party_id),
                ]
                voucher_description = f"ثبت چک دریافتی شمارهٔ {check_number.strip()} از {party['name']}"
            else:
                voucher_lines = [
                    VoucherLine("2001", amount, 0, party_id),
                    VoucherLine("2002", 0, amount, party_id),
                ]
                voucher_description = f"ثبت چک پرداختی شمارهٔ {check_number.strip()} به {party['name']}"
            voucher_id = self._create_voucher(
                connection, due_date, voucher_description, voucher_lines
            )
            connection.execute(
                "UPDATE checks SET registration_voucher_id=? WHERE id=?",
                (voucher_id, check_id),
            )
            return check_id

    def checks(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT c.*, p.name AS party_name, p.party_type,
                       a.name AS bank_account_name
                FROM checks c
                JOIN parties p ON p.id=c.party_id
                JOIN accounts a ON a.code=c.bank_account_code
                ORDER BY c.due_date, c.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def settle_check(self, check_id: int, settled_date: str) -> None:
        self._validate_jalali_date(settled_date, "تاریخ وصول یا پرداخت")
        with self._connection() as connection:
            check = connection.execute(
                "SELECT * FROM checks WHERE id=?", (check_id,)
            ).fetchone()
            if check is None:
                raise AccountingError("چک انتخاب‌شده یافت نشد.")
            if check["status"] != "pending":
                raise AccountingError("فقط چک در وضعیت در انتظار قابل وصول یا پرداخت است.")
            party = connection.execute(
                "SELECT name FROM parties WHERE id=?", (check["party_id"],)
            ).fetchone()
            if check["direction"] == "received":
                voucher_lines = [
                    VoucherLine(check["bank_account_code"], check["amount"], 0),
                    VoucherLine("1005", 0, check["amount"], check["party_id"]),
                ]
                description = f"وصول چک دریافتی شمارهٔ {check['check_number']} از {party['name']}"
                status = "paid"
            else:
                voucher_lines = [
                    VoucherLine("2002", check["amount"], 0, check["party_id"]),
                    VoucherLine(check["bank_account_code"], 0, check["amount"]),
                ]
                description = f"پرداخت چک صادره شمارهٔ {check['check_number']} به {party['name']}"
                status = "paid"
            voucher_id = self._create_voucher(
                connection, settled_date, description, voucher_lines
            )
            connection.execute(
                """
                UPDATE checks
                SET status=?, settled_date=?, settlement_voucher_id=?
                WHERE id=?
                """,
                (status, settled_date, voucher_id, check_id),
            )

    def return_check(self, check_id: int, returned_date: str) -> None:
        self._validate_jalali_date(returned_date, "تاریخ برگشت")
        with self._connection() as connection:
            check = connection.execute(
                "SELECT * FROM checks WHERE id=?", (check_id,)
            ).fetchone()
            if check is None:
                raise AccountingError("چک انتخاب‌شده یافت نشد.")
            if check["status"] not in ("pending", "paid", "deposited"):
                raise AccountingError("این چک قبلاً برگشت یا لغو شده است.")
            party = connection.execute(
                "SELECT name FROM parties WHERE id=?", (check["party_id"],)
            ).fetchone()
            if check["status"] in ("paid", "deposited"):
                if check["direction"] == "received":
                    voucher_lines = [
                        VoucherLine("1005", check["amount"], 0, check["party_id"]),
                        VoucherLine(check["bank_account_code"], 0, check["amount"]),
                    ]
                    description = f"برگشت چک دریافتی شمارهٔ {check['check_number']} از {party['name']}"
                else:
                    voucher_lines = [
                        VoucherLine(check["bank_account_code"], check["amount"], 0),
                        VoucherLine("2002", 0, check["amount"], check["party_id"]),
                    ]
                    description = f"برگشت چک پرداختی شمارهٔ {check['check_number']} به {party['name']}"
                voucher_id = self._create_voucher(
                    connection, returned_date, description, voucher_lines
                )
                connection.execute(
                    "UPDATE checks SET settlement_voucher_id=? WHERE id=?",
                    (voucher_id, check_id),
                )
            connection.execute(
                "UPDATE checks SET status='returned', settled_date=? WHERE id=?",
                (returned_date, check_id),
            )

    def cancel_check(self, check_id: int) -> None:
        with self._connection() as connection:
            check = connection.execute(
                "SELECT registration_voucher_id, status, due_date FROM checks WHERE id=?",
                (check_id,),
            ).fetchone()
            if check is None:
                raise AccountingError("چک انتخاب‌شده یافت نشد.")
            if check["status"] != "pending":
                raise AccountingError("فقط چک در انتظار و ثبت‌نشده را می‌توان لغو کرد.")
            if check["registration_voucher_id"]:
                protected = connection.execute(
                    """
                    SELECT id FROM invoices WHERE voucher_id=?
                    UNION ALL SELECT id FROM invoice_payments WHERE voucher_id=?
                    UNION ALL SELECT id FROM invoice_returns WHERE voucher_id=?
                    UNION ALL SELECT id FROM invoice_return_payments WHERE voucher_id=?
                    LIMIT 1
                    """,
                    (
                        check["registration_voucher_id"],
                        check["registration_voucher_id"],
                        check["registration_voucher_id"],
                        check["registration_voucher_id"],
                    ),
                ).fetchone()
                if protected:
                    raise AccountingError("سند این چک توسط عملیات تجاری دیگری استفاده شده است.")
                self._ensure_fiscal_date_open(
                    connection, check["due_date"]
                )
                connection.execute(
                    "UPDATE checks SET registration_voucher_id=NULL WHERE id=?",
                    (check_id,),
                )
                connection.execute(
                    "DELETE FROM voucher_lines WHERE voucher_id=?",
                    (check["registration_voucher_id"],),
                )
                connection.execute(
                    "DELETE FROM vouchers WHERE id=?",
                    (check["registration_voucher_id"],),
                )
            connection.execute(
                "UPDATE checks SET status='cancelled', registration_voucher_id=NULL WHERE id=?",
                (check_id,),
            )

    def add_product(
        self, code: str, name: str, unit: str = "عدد",
        purchase_price: int = 0, sale_price: int = 0,
        initial_stock: int = 0, item_type: str = "goods",
    ) -> int:
        if not code.strip() or not name.strip():
            raise AccountingError("کد و نام کالا یا خدمت الزامی است.")
        if item_type not in ("goods", "service"):
            raise AccountingError("نوع مورد باید کالا یا خدمت باشد.")
        if purchase_price < 0 or sale_price < 0:
            raise AccountingError("قیمت کالا یا خدمت نمی‌تواند منفی باشد.")
        if initial_stock < 0:
            raise AccountingError("موجودی اولیه نمی‌تواند منفی باشد.")
        if item_type == "service" and initial_stock:
            raise AccountingError("برای خدمت نمی‌توان موجودی انبار تعریف کرد.")
        with self._connection() as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO products
                    (code, name, unit, purchase_price, sale_price, item_type)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code.strip(), name.strip(), unit.strip() or "عدد",
                        purchase_price, sale_price, item_type,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError("کد کالا یا خدمت تکراری است.") from error
            product_id = int(cursor.lastrowid)
            if initial_stock > 0:
                movement = connection.execute(
                    """
                    INSERT INTO stock_movements
                    (date, reference, product_id, quantity, unit_cost, movement_type)
                    VALUES ('افتتاحیه', 'OPENING', ?, ?, ?, 'adjustment')
                    """,
                    (product_id, initial_stock, purchase_price),
                )
                self._add_inventory_cost_layer(
                    connection,
                    product_id,
                    int(movement.lastrowid),
                    "opening",
                    initial_stock,
                    initial_stock * purchase_price,
                )
            return product_id

    def products(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT p.*,
                       COALESCE(SUM(CASE WHEN s.movement_type='purchase'
                                         OR s.movement_type='adjustment'
                                         THEN s.quantity
                                         WHEN s.movement_type='sale'
                                         THEN -s.quantity ELSE 0 END), 0) AS stock,
                       COALESCE(c.quantity, 0) AS valued_stock,
                       COALESCE(c.value, 0) AS inventory_value,
                       CASE WHEN COALESCE(c.quantity, 0) > 0
                            THEN CAST((c.value + c.quantity / 2) / c.quantity AS INTEGER)
                            ELSE 0 END AS average_cost
                FROM products p
                LEFT JOIN stock_movements s ON s.product_id=p.id
                LEFT JOIN (
                    SELECT product_id,
                           SUM(remaining_quantity) AS quantity,
                           SUM(remaining_value) AS value
                    FROM inventory_cost_layers
                    WHERE remaining_quantity > 0
                    GROUP BY product_id
                ) c ON c.product_id=p.id
                GROUP BY p.id
                ORDER BY p.code
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def adjust_stock(
        self, product_id: int, new_quantity: int, date: str = "افتتاحیه",
        description: str = "تعدیل موجودی"
    ) -> None:
        if new_quantity < 0:
            raise AccountingError("موجودی نمی‌تواند منفی باشد.")
        if date != "افتتاحیه":
            self._validate_jalali_date(date, "تاریخ تعدیل موجودی")
        with self._connection() as connection:
            product = connection.execute(
                "SELECT id, purchase_price, item_type FROM products WHERE id=?",
                (product_id,),
            ).fetchone()
            if product is None:
                raise AccountingError("کالا یا خدمت انتخاب‌شده یافت نشد.")
            if product["item_type"] != "goods":
                raise AccountingError("تعدیل موجودی فقط برای کالا امکان‌پذیر است.")
            current = connection.execute(
                """
                SELECT COALESCE(SUM(
                    CASE WHEN movement_type='purchase' OR movement_type='adjustment'
                         THEN quantity
                         WHEN movement_type='sale' THEN -quantity
                         ELSE 0 END
                ), 0) AS stock
                FROM stock_movements WHERE product_id=?
                """,
                (product_id,),
            ).fetchone()["stock"]
            delta = new_quantity - current
            if delta == 0:
                return
            if date != "افتتاحیه":
                self._ensure_fiscal_date_open(connection, date)
            movement = connection.execute(
                """
                INSERT INTO stock_movements
                (date, reference, product_id, quantity, unit_cost, movement_type)
                VALUES (?, ?, ?, ?, ?, 'adjustment')
                """,
                (
                    date,
                    description,
                    product_id,
                    delta,
                    product["purchase_price"],
                ),
            )
            cost_method = connection.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
            ).fetchone()["setting_value"]
            if delta > 0:
                self._add_inventory_cost_layer(
                    connection,
                    product_id,
                    int(movement.lastrowid),
                    "adjustment",
                    delta,
                    delta * product["purchase_price"],
                )
                if cost_method == "weighted_average":
                    self._merge_weighted_average_layers(
                        connection, product_id
                    )
            else:
                adjustment_cost = self._consume_inventory_cost(
                    connection,
                    product_id,
                    -delta,
                    int(movement.lastrowid),
                    cost_method,
                )
                connection.execute(
                    "UPDATE stock_movements SET unit_cost=? WHERE id=?",
                    (
                        self._round_ratio(adjustment_cost, -delta),
                        int(movement.lastrowid),
                    ),
                )

    def create_invoice(
        self, invoice_type: str, date: str, party_id: int,
        lines: Iterable[tuple[int, int, int]], description: str = "",
        discount_amount: int = 0, vat_rate_percent: Decimal = Decimal(0),
    ) -> int:
        if invoice_type not in ("purchase", "sale"):
            raise AccountingError("نوع فاکتور معتبر نیست.")
        if not JALALI_DATE.fullmatch(date):
            raise AccountingError("تاریخ فاکتور به شکل سال/ماه/روز باشد.")
        normalized = list(lines)
        if not normalized:
            raise AccountingError("فاکتور دست‌کم باید یک ردیف کالا داشته باشد.")
        if any(product_id <= 0 or quantity <= 0 or unit_price < 0 for product_id, quantity, unit_price in normalized):
            raise AccountingError("کالا، تعداد و قیمت ردیف‌های فاکتور معتبر نیست.")
        if discount_amount < 0:
            raise AccountingError("تخفیف نمی‌تواند منفی باشد.")
        if (
            not vat_rate_percent.is_finite()
            or vat_rate_percent < 0
            or vat_rate_percent > 100
        ):
            raise AccountingError("نرخ ارزش افزوده باید بین صفر تا صد باشد.")
        subtotal = sum(quantity * unit_price for _, quantity, unit_price in normalized)
        if discount_amount > subtotal:
            raise AccountingError("تخفیف نمی‌تواند از جمع ردیف‌های فاکتور بیشتر باشد.")
        vat_base = subtotal - discount_amount
        vat_amount = int(
            (Decimal(vat_base) * vat_rate_percent / Decimal(100)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

        with self._connection() as connection:
            self._ensure_fiscal_date_open(connection, date)
            party = connection.execute(
                "SELECT id, party_type FROM parties WHERE id=?",
                (party_id,),
            ).fetchone()
            if party is None:
                raise AccountingError("طرف حساب انتخاب‌شده وجود ندارد.")
            expected_party = "supplier" if invoice_type == "purchase" else "customer"
            if party["party_type"] != expected_party:
                raise AccountingError("نوع طرف حساب با نوع فاکتور سازگار نیست.")
            for product_id, _, _ in normalized:
                product = connection.execute(
                    "SELECT item_type FROM products WHERE id=?", (product_id,)
                ).fetchone()
                if product is None:
                    raise AccountingError("یکی از کالاها یا خدمات فاکتور معتبر نیست.")
            cursor = connection.execute(
                """
                INSERT INTO invoices
                (invoice_type, date, party_id, description, discount_amount,
                 vat_rate_percent, vat_amount)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_type, date, party_id, description.strip(),
                    discount_amount, str(vat_rate_percent), vat_amount,
                ),
            )
            invoice_id = int(cursor.lastrowid)
            connection.executemany(
                """
                INSERT INTO invoice_lines (invoice_id, product_id, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                [(invoice_id, product_id, quantity, unit_price)
                 for product_id, quantity, unit_price in normalized],
            )
            return invoice_id

    def post_invoice(self, invoice_id: int) -> int:
        with self._connection() as connection:
            invoice = connection.execute(
                "SELECT * FROM invoices WHERE id=?", (invoice_id,)
            ).fetchone()
            if invoice is None:
                raise AccountingError("فاکتور یافت نشد.")
            if invoice["status"] == "posted":
                raise AccountingError("این فاکتور قبلاً ثبت نهایی شده است.")
            lines = connection.execute(
                """
                SELECT l.*, p.purchase_price, p.name AS product_name, p.item_type
                FROM invoice_lines l JOIN products p ON p.id=l.product_id
                WHERE l.invoice_id=?
                """,
                (invoice_id,),
            ).fetchall()
            subtotal = sum(row["quantity"] * row["unit_price"] for row in lines)
            total = subtotal - invoice["discount_amount"] + invoice["vat_amount"]
            if total <= 0:
                raise AccountingError("مبلغ فاکتور باید بیشتر از صفر باشد.")
            if invoice["invoice_type"] == "sale":
                requested_by_product: dict[int, tuple[int, str]] = {}
                for row in lines:
                    if row["item_type"] != "goods":
                        continue
                    quantity, product_name = requested_by_product.get(
                        row["product_id"], (0, row["product_name"])
                    )
                    requested_by_product[row["product_id"]] = (
                        quantity + row["quantity"],
                        product_name,
                    )
                for product_id, (requested, product_name) in requested_by_product.items():
                    available = connection.execute(
                        """
                        SELECT COALESCE(SUM(CASE WHEN movement_type='purchase'
                                                 OR movement_type='adjustment'
                                                 THEN quantity
                                                 WHEN movement_type='sale'
                                                 THEN -quantity ELSE 0 END), 0) AS stock
                        FROM stock_movements WHERE product_id=?
                        """,
                        (product_id,),
                    ).fetchone()["stock"]
                    if available < requested:
                        raise AccountingError(
                            f"موجودی کالا «{product_name}» برای فروش کافی نیست."
                        )
            cost_method = connection.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
            ).fetchone()["setting_value"]
            if invoice["invoice_type"] == "sale":
                goods_subtotal = sum(
                    row["quantity"] * row["unit_price"]
                    for row in lines
                    if row["item_type"] == "goods"
                )
                service_subtotal = subtotal - goods_subtotal
                voucher_lines = [VoucherLine("1101", total, 0)]
                if goods_subtotal:
                    voucher_lines.append(VoucherLine("4001", 0, goods_subtotal))
                if service_subtotal:
                    voucher_lines.append(VoucherLine("4002", 0, service_subtotal))
                if invoice["discount_amount"]:
                    voucher_lines.append(
                        VoucherLine("4003", invoice["discount_amount"], 0)
                    )
                if invoice["vat_amount"]:
                    voucher_lines.append(VoucherLine("2101", 0, invoice["vat_amount"]))
                cogs = 0
                for row in lines:
                    if row["item_type"] != "goods":
                        continue
                    movement = connection.execute(
                        """
                        INSERT INTO stock_movements
                        (date, reference, product_id, quantity, unit_cost, movement_type)
                        VALUES (?, ?, ?, ?, 0, 'sale')
                        """,
                        (invoice["date"], f"INV-{invoice_id}", row["product_id"], row["quantity"]),
                    )
                    line_cogs = self._consume_inventory_cost(
                        connection,
                        row["product_id"],
                        row["quantity"],
                        int(movement.lastrowid),
                        cost_method,
                    )
                    connection.execute(
                        "UPDATE stock_movements SET unit_cost=? WHERE id=?",
                        (
                            self._round_ratio(line_cogs, row["quantity"]),
                            int(movement.lastrowid),
                        ),
                    )
                    cogs += line_cogs
                if cogs:
                    voucher_lines.extend([
                        VoucherLine("5001", cogs, 0),
                        VoucherLine("1201", 0, cogs),
                    ])
            else:
                discount_left = invoice["discount_amount"]
                subtotal_left = subtotal
                inventory_cost = 0
                service_cost = 0
                inventory_product_ids = set()
                for index, row in enumerate(lines):
                    gross_value = row["quantity"] * row["unit_price"]
                    if index == len(lines) - 1:
                        line_discount = discount_left
                    elif subtotal_left > 0:
                        line_discount = self._round_ratio(
                            gross_value * discount_left, subtotal_left
                        )
                    else:
                        line_discount = 0
                    line_discount = min(line_discount, gross_value, discount_left)
                    net_value = gross_value - line_discount
                    discount_left -= line_discount
                    subtotal_left -= gross_value
                    if row["item_type"] == "service":
                        service_cost += net_value
                        continue

                    inventory_cost += net_value
                    inventory_product_ids.add(row["product_id"])
                    movement = connection.execute(
                        """
                        INSERT INTO stock_movements
                        (date, reference, product_id, quantity, unit_cost, movement_type)
                        VALUES (?, ?, ?, ?, ?, 'purchase')
                        """,
                        (
                            invoice["date"], f"INV-{invoice_id}", row["product_id"],
                            row["quantity"],
                            self._round_ratio(net_value, row["quantity"]),
                        ),
                    )
                    self._add_inventory_cost_layer(
                        connection,
                        row["product_id"],
                        int(movement.lastrowid),
                        "purchase",
                        row["quantity"],
                        net_value,
                    )
                voucher_lines = []
                if inventory_cost:
                    voucher_lines.append(VoucherLine("1201", inventory_cost, 0))
                if service_cost:
                    voucher_lines.append(VoucherLine("6020", service_cost, 0))
                if invoice["vat_amount"]:
                    voucher_lines.append(
                        VoucherLine("1401", invoice["vat_amount"], 0)
                    )
                voucher_lines.append(
                    VoucherLine("2001", 0, total, invoice["party_id"])
                )
                if cost_method == "weighted_average":
                    for product_id in inventory_product_ids:
                        self._merge_weighted_average_layers(
                            connection, product_id
                        )
            voucher_id = self._create_voucher(
                connection,
                invoice["date"],
                f"ثبت خودکار {('فاکتور فروش' if invoice['invoice_type'] == 'sale' else 'فاکتور خرید')} شماره {invoice_id}",
                voucher_lines,
            )
            connection.execute(
                "UPDATE invoices SET status='posted', voucher_id=? WHERE id=?",
                (voucher_id, invoice_id),
            )
            return voucher_id

    def delete_invoice_draft(self, invoice_id: int) -> None:
        with self._connection() as connection:
            invoice = connection.execute(
                "SELECT status FROM invoices WHERE id=?", (invoice_id,)
            ).fetchone()
            if invoice is None:
                raise AccountingError("پیش‌نویس فاکتور یافت نشد.")
            if invoice["status"] != "draft":
                raise AccountingError("فاکتور نهایی‌شده قابل حذف نیست.")
            connection.execute(
                "DELETE FROM invoices WHERE id=?", (invoice_id,)
            )

    def record_invoice_payment(
        self,
        invoice_id: int,
        date: str,
        amount: int,
        settlement_account_code: str,
    ) -> int:
        self._validate_jalali_date(date, "تاریخ دریافت/پرداخت")
        if amount <= 0:
            raise AccountingError("مبلغ دریافت/پرداخت باید بیشتر از صفر باشد.")
        with self._connection() as connection:
            invoice = connection.execute(
                "SELECT * FROM invoices WHERE id=?", (invoice_id,)
            ).fetchone()
            if invoice is None:
                raise AccountingError("فاکتور یافت نشد.")
            if invoice["status"] != "posted":
                raise AccountingError("ابتدا فاکتور را ثبت نهایی کنید.")
            invoice_totals = connection.execute(
                """
                SELECT COALESCE(SUM(quantity*unit_price), 0) AS subtotal
                FROM invoice_lines WHERE invoice_id=?
                """,
                (invoice_id,),
            ).fetchone()
            invoice_total = (
                invoice_totals["subtotal"]
                - invoice["discount_amount"]
                + invoice["vat_amount"]
            )
            paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM invoice_payments WHERE invoice_id=?",
                (invoice_id,),
            ).fetchone()["total"]
            returned = connection.execute(
                """
                SELECT COALESCE(SUM(return_total), 0) AS total
                FROM (
                    SELECT r.id,
                           SUM(rl.quantity*rl.unit_price)
                               - r.discount_amount + r.vat_amount AS return_total
                    FROM invoice_returns r
                    JOIN invoice_return_lines rl ON rl.return_id=r.id
                    WHERE r.invoice_id=? AND r.status='posted'
                    GROUP BY r.id
                )
                """,
                (invoice_id,),
            ).fetchone()["total"]
            if amount > invoice_total - paid - returned:
                raise AccountingError("مبلغ از ماندهٔ تسویهٔ فاکتور بیشتر است.")
            settlement_account = connection.execute(
                "SELECT category, name FROM accounts WHERE code=?",
                (settlement_account_code,),
            ).fetchone()
            if (
                settlement_account is None
                or settlement_account["category"] != "asset"
                or not (
                    settlement_account_code.startswith(("1001", "1002", "1003"))
                    or any(
                        keyword in settlement_account["name"]
                        for keyword in ("صندوق", "بانک", "تنخواه")
                    )
                )
            ):
                raise AccountingError("حساب تسویه باید صندوق، بانک یا تنخواه باشد.")

            if invoice["invoice_type"] == "sale":
                voucher_lines = [
                    VoucherLine(settlement_account_code, amount, 0),
                    VoucherLine("1101", 0, amount, invoice["party_id"]),
                ]
                description = f"دریافت بابت فاکتور فروش شماره {invoice_id}"
            else:
                voucher_lines = [
                    VoucherLine("2001", amount, 0, invoice["party_id"]),
                    VoucherLine(settlement_account_code, 0, amount),
                ]
                description = f"پرداخت بابت فاکتور خرید شماره {invoice_id}"
            voucher_id = self._create_voucher(
                connection, date, description, voucher_lines
            )
            cursor = connection.execute(
                """
                INSERT INTO invoice_payments
                (invoice_id, date, amount, settlement_account_code, voucher_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (invoice_id, date, amount, settlement_account_code, voucher_id),
            )
            return int(cursor.lastrowid)

    def record_invoice_check_payment(
        self,
        invoice_id: int,
        payment_date: str,
        amount: int,
        check_number: str,
        due_date: str,
        bank_account_code: str = "1002",
        bank_name: str = "",
    ) -> int:
        self._validate_jalali_date(payment_date, "تاریخ ثبت چک")
        self._validate_jalali_date(due_date, "تاریخ سررسید چک")
        if amount <= 0:
            raise AccountingError("مبلغ چک باید بیشتر از صفر باشد.")
        with self._connection() as connection:
            invoice = connection.execute(
                "SELECT * FROM invoices WHERE id=?", (invoice_id,)
            ).fetchone()
            if invoice is None:
                raise AccountingError("فاکتور یافت نشد.")
            if invoice["status"] != "posted":
                raise AccountingError("ابتدا فاکتور را ثبت نهایی کنید.")
            totals = connection.execute(
                """
                SELECT COALESCE(SUM(quantity*unit_price), 0) AS subtotal
                FROM invoice_lines WHERE invoice_id=?
                """,
                (invoice_id,),
            ).fetchone()
            invoice_total = (
                totals["subtotal"]
                - invoice["discount_amount"]
                + invoice["vat_amount"]
            )
            paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM invoice_payments WHERE invoice_id=?",
                (invoice_id,),
            ).fetchone()["total"]
            returned = connection.execute(
                """
                SELECT COALESCE(SUM(return_total), 0) AS total
                FROM (
                    SELECT r.id,
                           SUM(rl.quantity*rl.unit_price)
                               - r.discount_amount + r.vat_amount AS return_total
                    FROM invoice_returns r
                    JOIN invoice_return_lines rl ON rl.return_id=r.id
                    WHERE r.invoice_id=? AND r.status='posted'
                    GROUP BY r.id
                )
                """,
                (invoice_id,),
            ).fetchone()["total"]
            if amount > invoice_total - paid - returned:
                raise AccountingError("مبلغ چک از ماندهٔ تسویهٔ فاکتور بیشتر است.")
            bank_account = connection.execute(
                "SELECT category, name FROM accounts WHERE code=?",
                (bank_account_code,),
            ).fetchone()
            if (
                bank_account is None
                or bank_account["category"] != "asset"
                or not (
                    bank_account_code.startswith("1002")
                    or "بانک" in bank_account["name"]
                )
            ):
                raise AccountingError("سرفصل حساب بانکی چک معتبر نیست.")
            party = connection.execute(
                "SELECT name FROM parties WHERE id=?", (invoice["party_id"],)
            ).fetchone()
            if not check_number.strip():
                raise AccountingError("شمارهٔ چک الزامی است.")
            direction = "received" if invoice["invoice_type"] == "sale" else "issued"
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO checks
                    (direction, party_id, invoice_id, check_number, due_date, amount,
                     bank_name, bank_account_code, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        direction,
                        invoice["party_id"],
                        invoice_id,
                        check_number.strip(),
                        due_date,
                        amount,
                        bank_name.strip(),
                        bank_account_code,
                        f"چک مرتبط با فاکتور {'فروش' if invoice['invoice_type'] == 'sale' else 'خرید'} شمارهٔ {invoice_id}",
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise AccountingError("این شماره چک قبلاً برای همین جهت ثبت شده است.") from error
            check_id = int(cursor.lastrowid)
            if direction == "received":
                voucher_lines = [
                    VoucherLine("1005", amount, 0, invoice["party_id"]),
                    VoucherLine("1101", 0, amount, invoice["party_id"]),
                ]
            else:
                voucher_lines = [
                    VoucherLine("2001", amount, 0, invoice["party_id"]),
                    VoucherLine("2002", 0, amount, invoice["party_id"]),
                ]
            voucher_description = (
                f"ثبت چک {'دریافتی' if direction == 'received' else 'پرداختی'} "
                f"شمارهٔ {check_number.strip()} بابت فاکتور {invoice_id}"
            )
            voucher_id = self._create_voucher(
                connection, payment_date, voucher_description, voucher_lines
            )
            connection.execute(
                "UPDATE checks SET registration_voucher_id=? WHERE id=?",
                (voucher_id, check_id),
            )
            payment = connection.execute(
                """
                INSERT INTO invoice_payments
                (invoice_id, date, amount, settlement_account_code, voucher_id,
                 payment_method, check_id)
                VALUES (?, ?, ?, ?, ?, 'check', ?)
                """,
                (
                    invoice_id,
                    payment_date,
                    amount,
                    bank_account_code,
                    voucher_id,
                    check_id,
                ),
            )
            return int(payment.lastrowid)

    def invoice_lines(self, invoice_id: int) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT l.id, l.invoice_id, l.product_id, l.quantity, l.unit_price,
                       p.name AS product_name, p.item_type,
                       COALESCE((
                           SELECT SUM(rl.quantity)
                           FROM invoice_return_lines rl
                           JOIN invoice_returns r ON r.id=rl.return_id
                           WHERE rl.invoice_line_id=l.id AND r.status='posted'
                       ), 0) AS returned_quantity
                FROM invoice_lines l
                JOIN products p ON p.id=l.product_id
                WHERE l.invoice_id=?
                ORDER BY l.id
                """,
                (invoice_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_invoice_return(
        self,
        invoice_id: int,
        date: str,
        lines: Iterable[tuple[int, int]],
        description: str = "",
    ) -> int:
        self._validate_jalali_date(date, "تاریخ برگشت")
        normalized = list(lines)
        if not normalized or any(line_id <= 0 or quantity <= 0 for line_id, quantity in normalized):
            raise AccountingError("برای برگشت، دست‌کم یک ردیف با تعداد معتبر لازم است.")
        if len({line_id for line_id, _ in normalized}) != len(normalized):
            raise AccountingError("هر ردیف فاکتور را فقط یک‌بار در برگشت وارد کنید.")

        with self._connection() as connection:
            invoice = connection.execute(
                "SELECT * FROM invoices WHERE id=?", (invoice_id,)
            ).fetchone()
            if invoice is None or invoice["status"] != "posted":
                raise AccountingError("برگشت فقط برای فاکتور نهایی‌شده امکان‌پذیر است.")
            self._ensure_fiscal_date_open(connection, date)
            subtotal = connection.execute(
                """
                SELECT COALESCE(SUM(quantity*unit_price), 0) AS subtotal
                FROM invoice_lines WHERE invoice_id=?
                """,
                (invoice_id,),
            ).fetchone()["subtotal"]
            previous = connection.execute(
                """
                SELECT COALESCE(SUM(subtotal), 0) AS subtotal,
                       COALESCE(SUM(discount_amount), 0) AS discount,
                       COALESCE(SUM(vat_amount), 0) AS vat
                FROM (
                    SELECT r.id, r.discount_amount, r.vat_amount,
                           SUM(rl.quantity*rl.unit_price) AS subtotal
                    FROM invoice_returns r
                    JOIN invoice_return_lines rl ON rl.return_id=r.id
                    WHERE r.invoice_id=? AND r.status='posted'
                    GROUP BY r.id
                )
                """,
                (invoice_id,),
            ).fetchone()
            selected_subtotal = 0
            for invoice_line_id, quantity in normalized:
                original = connection.execute(
                    """
                    SELECT l.quantity, l.unit_price, l.invoice_id,
                           COALESCE((
                               SELECT SUM(rl.quantity)
                               FROM invoice_return_lines rl
                               JOIN invoice_returns r ON r.id=rl.return_id
                               WHERE rl.invoice_line_id=l.id AND r.status='posted'
                           ), 0) AS returned_quantity
                    FROM invoice_lines l WHERE l.id=?
                    """,
                    (invoice_line_id,),
                ).fetchone()
                if original is None or original["invoice_id"] != invoice_id:
                    raise AccountingError("یکی از ردیف‌ها متعلق به این فاکتور نیست.")
                if quantity > original["quantity"] - original["returned_quantity"]:
                    raise AccountingError("تعداد برگشتی از تعداد باقیماندهٔ ردیف بیشتر است.")
                selected_subtotal += quantity * original["unit_price"]

            cumulative_subtotal = previous["subtotal"] + selected_subtotal
            if cumulative_subtotal > subtotal:
                raise AccountingError("مبلغ برگشت از مبلغ فاکتور بیشتر است.")
            cumulative_discount = min(
                invoice["discount_amount"],
                self._round_ratio(
                    invoice["discount_amount"] * cumulative_subtotal, subtotal
                ),
            )
            return_discount = cumulative_discount - previous["discount"]
            original_vat_base = subtotal - invoice["discount_amount"]
            cumulative_vat = (
                min(
                    invoice["vat_amount"],
                    self._round_ratio(
                        invoice["vat_amount"]
                        * (cumulative_subtotal - cumulative_discount),
                        original_vat_base,
                    ),
                )
                if original_vat_base
                else 0
            )
            return_vat = cumulative_vat - previous["vat"]
            cursor = connection.execute(
                """
                INSERT INTO invoice_returns
                (invoice_id, date, description, discount_amount, vat_amount)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    invoice_id, date, description.strip(),
                    return_discount, return_vat,
                ),
            )
            return_id = int(cursor.lastrowid)
            connection.executemany(
                """
                INSERT INTO invoice_return_lines
                (return_id, invoice_line_id, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (
                        return_id,
                        invoice_line_id,
                        quantity,
                        connection.execute(
                            "SELECT unit_price FROM invoice_lines WHERE id=?",
                            (invoice_line_id,),
                        ).fetchone()["unit_price"],
                    )
                    for invoice_line_id, quantity in normalized
                ],
            )
            return return_id

    def post_invoice_return(self, return_id: int) -> int:
        with self._connection() as connection:
            returned = connection.execute(
                """
                SELECT r.*, i.invoice_type, i.party_id, i.status AS invoice_status,
                       i.id AS original_invoice_id
                FROM invoice_returns r JOIN invoices i ON i.id=r.invoice_id
                WHERE r.id=?
                """,
                (return_id,),
            ).fetchone()
            if returned is None:
                raise AccountingError("برگشت فاکتور یافت نشد.")
            if returned["status"] == "posted":
                raise AccountingError("این برگشت قبلاً ثبت نهایی شده است.")
            if returned["invoice_status"] != "posted":
                raise AccountingError("فاکتور اصلی باید نهایی‌شده باشد.")
            lines = connection.execute(
                """
                SELECT rl.*, il.product_id, p.item_type, p.name AS product_name
                FROM invoice_return_lines rl
                JOIN invoice_lines il ON il.id=rl.invoice_line_id
                JOIN products p ON p.id=il.product_id
                WHERE rl.return_id=?
                ORDER BY rl.id
                """,
                (return_id,),
            ).fetchall()
            if not lines:
                raise AccountingError("برگشت باید دست‌کم یک ردیف داشته باشد.")
            invoice_amounts = connection.execute(
                """
                SELECT i.discount_amount, i.vat_amount,
                       SUM(il.quantity*il.unit_price) AS subtotal
                FROM invoices i
                JOIN invoice_lines il ON il.invoice_id=i.id
                WHERE i.id=?
                GROUP BY i.id
                """,
                (returned["original_invoice_id"],),
            ).fetchone()
            previous_returns = connection.execute(
                """
                SELECT COALESCE(SUM(subtotal), 0) AS subtotal,
                       COALESCE(SUM(discount_amount), 0) AS discount,
                       COALESCE(SUM(vat_amount), 0) AS vat
                FROM (
                    SELECT r.id, r.discount_amount, r.vat_amount,
                           SUM(rl.quantity*rl.unit_price) AS subtotal
                    FROM invoice_returns r
                    JOIN invoice_return_lines rl ON rl.return_id=r.id
                    WHERE r.invoice_id=? AND r.status='posted'
                    GROUP BY r.id
                )
                """,
                (returned["original_invoice_id"],),
            ).fetchone()
            current_subtotal = sum(
                row["quantity"] * row["unit_price"] for row in lines
            )
            cumulative_subtotal = previous_returns["subtotal"] + current_subtotal
            cumulative_discount = min(
                invoice_amounts["discount_amount"],
                self._round_ratio(
                    invoice_amounts["discount_amount"] * cumulative_subtotal,
                    invoice_amounts["subtotal"],
                ),
            )
            current_discount = cumulative_discount - previous_returns["discount"]
            original_vat_base = (
                invoice_amounts["subtotal"] - invoice_amounts["discount_amount"]
            )
            cumulative_vat = (
                min(
                    invoice_amounts["vat_amount"],
                    self._round_ratio(
                        invoice_amounts["vat_amount"]
                        * (cumulative_subtotal - cumulative_discount),
                        original_vat_base,
                    ),
                )
                if original_vat_base
                else 0
            )
            current_vat = cumulative_vat - previous_returns["vat"]
            connection.execute(
                """
                UPDATE invoice_returns
                SET discount_amount=?, vat_amount=? WHERE id=?
                """,
                (current_discount, current_vat, return_id),
            )
            returned = connection.execute(
                """
                SELECT r.*, i.invoice_type, i.party_id, i.status AS invoice_status,
                       i.id AS original_invoice_id
                FROM invoice_returns r JOIN invoices i ON i.id=r.invoice_id
                WHERE r.id=?
                """,
                (return_id,),
            ).fetchone()
            for row in lines:
                already_returned = connection.execute(
                    """
                    SELECT COALESCE(SUM(rl.quantity), 0) AS quantity
                    FROM invoice_return_lines rl
                    JOIN invoice_returns r ON r.id=rl.return_id
                    WHERE rl.invoice_line_id=? AND r.status='posted'
                    """,
                    (row["invoice_line_id"],),
                ).fetchone()["quantity"]
                original_quantity = connection.execute(
                    "SELECT quantity FROM invoice_lines WHERE id=?",
                    (row["invoice_line_id"],),
                ).fetchone()["quantity"]
                if already_returned + row["quantity"] > original_quantity:
                    raise AccountingError("تعداد برگشتی از تعداد باقیماندهٔ ردیف بیشتر است.")

            subtotal = sum(row["quantity"] * row["unit_price"] for row in lines)
            total = subtotal - returned["discount_amount"] + returned["vat_amount"]
            if total <= 0:
                raise AccountingError("مبلغ برگشت باید بیشتر از صفر باشد.")
            discount_left = returned["discount_amount"]
            subtotal_left = subtotal
            goods_net = 0
            service_net = 0
            for index, row in enumerate(lines):
                gross = row["quantity"] * row["unit_price"]
                if index == len(lines) - 1:
                    line_discount = discount_left
                elif subtotal_left > 0:
                    line_discount = self._round_ratio(
                        gross * discount_left, subtotal_left
                    )
                else:
                    line_discount = 0
                line_discount = min(line_discount, gross, discount_left)
                net = gross - line_discount
                discount_left -= line_discount
                subtotal_left -= gross
                if row["item_type"] == "goods":
                    goods_net += net
                else:
                    service_net += net

            voucher_lines: list[VoucherLine] = []
            if returned["invoice_type"] == "sale":
                if subtotal - returned["discount_amount"]:
                    voucher_lines.append(
                        VoucherLine(
                            "4003", subtotal - returned["discount_amount"], 0
                        )
                    )
                if returned["vat_amount"]:
                    voucher_lines.append(VoucherLine("2101", returned["vat_amount"], 0))
                voucher_lines.append(VoucherLine("1101", 0, total, returned["party_id"]))
                returned_quantity_by_product: dict[int, int] = {}
                for row in lines:
                    if row["item_type"] != "goods":
                        continue
                    original_cost = connection.execute(
                        """
                        SELECT COALESCE(SUM(a.cost_amount), 0) AS value,
                               COALESCE(SUM(a.quantity), 0) AS quantity
                        FROM stock_movements s
                        JOIN inventory_cost_allocations a
                          ON a.stock_movement_id=s.id
                        WHERE s.reference=? AND s.product_id=?
                          AND s.movement_type='sale'
                        """,
                        (f"INV-{returned['original_invoice_id']}", row["product_id"]),
                    ).fetchone()
                    if original_cost["quantity"] < row["quantity"]:
                        raise AccountingError("فاکتور اصلی بهای تمام‌شدهٔ کافی برای برگشت ندارد.")
                    if row["product_id"] not in returned_quantity_by_product:
                        returned_quantity_by_product[row["product_id"]] = connection.execute(
                            """
                            SELECT COALESCE(SUM(rl.quantity), 0) AS quantity
                            FROM invoice_return_lines rl
                            JOIN invoice_returns r ON r.id=rl.return_id
                            JOIN invoice_lines il ON il.id=rl.invoice_line_id
                            WHERE r.invoice_id=? AND r.status='posted'
                              AND il.product_id=?
                            """,
                            (
                                returned["original_invoice_id"],
                                row["product_id"],
                            ),
                        ).fetchone()["quantity"]
                    previous_quantity = returned_quantity_by_product[row["product_id"]]
                    cumulative_quantity = previous_quantity + row["quantity"]
                    if cumulative_quantity > original_cost["quantity"]:
                        raise AccountingError("تعداد برگشتی از کالای فروش‌رفته بیشتر است.")
                    cost = (
                        self._round_ratio(
                            original_cost["value"] * cumulative_quantity,
                            original_cost["quantity"],
                        )
                        - self._round_ratio(
                            original_cost["value"] * previous_quantity,
                            original_cost["quantity"],
                        )
                    )
                    returned_quantity_by_product[row["product_id"]] = cumulative_quantity
                    movement = connection.execute(
                        """
                        INSERT INTO stock_movements
                        (date, reference, product_id, quantity, unit_cost, movement_type)
                        VALUES (?, ?, ?, ?, ?, 'adjustment')
                        """,
                        (
                            returned["date"], f"RETURN-{return_id}",
                            row["product_id"], row["quantity"],
                            self._round_ratio(cost, row["quantity"]),
                        ),
                    )
                    self._add_inventory_cost_layer(
                        connection,
                        row["product_id"],
                        int(movement.lastrowid),
                        "adjustment",
                        row["quantity"],
                        cost,
                    )
                    if cost:
                        voucher_lines.extend(
                            [VoucherLine("1201", cost, 0), VoucherLine("5001", 0, cost)]
                        )
                    method = connection.execute(
                        "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
                    ).fetchone()["setting_value"]
                    if method == "weighted_average":
                        self._merge_weighted_average_layers(
                            connection, row["product_id"]
                        )
            else:
                requested_by_product: dict[int, tuple[int, str]] = {}
                for row in lines:
                    if row["item_type"] != "goods":
                        continue
                    quantity, name = requested_by_product.get(
                        row["product_id"], (0, row["product_name"])
                    )
                    requested_by_product[row["product_id"]] = (
                        quantity + row["quantity"], name
                    )
                for product_id, (requested, product_name) in requested_by_product.items():
                    available = connection.execute(
                        """
                        SELECT COALESCE(SUM(
                            CASE WHEN movement_type IN ('purchase', 'adjustment')
                                 THEN quantity WHEN movement_type='sale'
                                 THEN -quantity ELSE 0 END
                        ), 0) AS stock
                        FROM stock_movements WHERE product_id=?
                        """,
                        (product_id,),
                    ).fetchone()["stock"]
                    if available < requested:
                        raise AccountingError(
                            f"موجودی کالا «{product_name}» برای برگشت به فروشنده کافی نیست."
                        )
                method = connection.execute(
                    "SELECT setting_value FROM app_settings WHERE setting_key='inventory_cost_method'"
                ).fetchone()["setting_value"]
                inventory_cost = 0
                for row in lines:
                    if row["item_type"] != "goods":
                        continue
                    movement = connection.execute(
                        """
                        INSERT INTO stock_movements
                        (date, reference, product_id, quantity, unit_cost, movement_type)
                        VALUES (?, ?, ?, ?, 0, 'sale')
                        """,
                        (
                            returned["date"], f"RETURN-{return_id}",
                            row["product_id"], row["quantity"],
                        ),
                    )
                    cost = self._consume_inventory_cost(
                        connection,
                        row["product_id"],
                        row["quantity"],
                        int(movement.lastrowid),
                        method,
                    )
                    connection.execute(
                        "UPDATE stock_movements SET unit_cost=? WHERE id=?",
                        (self._round_ratio(cost, row["quantity"]), int(movement.lastrowid)),
                    )
                    inventory_cost += cost
                voucher_lines.append(VoucherLine("2001", total, 0, returned["party_id"]))
                if returned["vat_amount"]:
                    voucher_lines.append(VoucherLine("1401", 0, returned["vat_amount"]))
                if inventory_cost:
                    voucher_lines.append(VoucherLine("1201", 0, inventory_cost))
                if service_net:
                    voucher_lines.append(VoucherLine("6020", 0, service_net))
                purchase_return_difference = goods_net - inventory_cost
                if purchase_return_difference > 0:
                    voucher_lines.append(
                        VoucherLine("5003", 0, purchase_return_difference)
                    )
                elif purchase_return_difference < 0:
                    voucher_lines.append(
                        VoucherLine("5003", -purchase_return_difference, 0)
                    )

            voucher_id = self._create_voucher(
                connection,
                returned["date"],
                f"ثبت خودکار برگشت فاکتور شماره {returned['original_invoice_id']}",
                voucher_lines,
            )
            connection.execute(
                "UPDATE invoice_returns SET status='posted', voucher_id=? WHERE id=?",
                (voucher_id, return_id),
            )
            return voucher_id

    def delete_invoice_return_draft(self, return_id: int) -> None:
        with self._connection() as connection:
            returned = connection.execute(
                "SELECT status FROM invoice_returns WHERE id=?", (return_id,)
            ).fetchone()
            if returned is None:
                raise AccountingError("پیش‌نویس برگشت یافت نشد.")
            if returned["status"] != "draft":
                raise AccountingError("برگشت نهایی‌شده قابل حذف نیست.")
            connection.execute(
                "DELETE FROM invoice_returns WHERE id=?", (return_id,)
            )

    def record_invoice_return_payment(
        self,
        return_id: int,
        date: str,
        amount: int,
        settlement_account_code: str,
    ) -> int:
        self._validate_jalali_date(date, "تاریخ استرداد/دریافت")
        if amount <= 0:
            raise AccountingError("مبلغ استرداد/دریافت باید بیشتر از صفر باشد.")
        with self._connection() as connection:
            returned = connection.execute(
                """
                SELECT r.*, i.invoice_type, i.party_id
                FROM invoice_returns r JOIN invoices i ON i.id=r.invoice_id
                WHERE r.id=?
                """,
                (return_id,),
            ).fetchone()
            if returned is None or returned["status"] != "posted":
                raise AccountingError("ابتدا برگشت فاکتور را ثبت نهایی کنید.")
            subtotal = connection.execute(
                """
                SELECT COALESCE(SUM(quantity*unit_price), 0) AS subtotal
                FROM invoice_return_lines WHERE return_id=?
                """,
                (return_id,),
            ).fetchone()["subtotal"]
            return_total = subtotal - returned["discount_amount"] + returned["vat_amount"]
            paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) AS paid FROM invoice_return_payments WHERE return_id=?",
                (return_id,),
            ).fetchone()["paid"]
            invoice_summary = connection.execute(
                """
                SELECT COALESCE(SUM(l.quantity*l.unit_price), 0)
                           - i.discount_amount + i.vat_amount AS total
                FROM invoices i
                LEFT JOIN invoice_lines l ON l.invoice_id=i.id
                WHERE i.id=?
                GROUP BY i.id
                """,
                (returned["invoice_id"],),
            ).fetchone()
            invoice_paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) AS paid FROM invoice_payments WHERE invoice_id=?",
                (returned["invoice_id"],),
            ).fetchone()["paid"]
            invoice_returned = connection.execute(
                """
                SELECT COALESCE(SUM(return_total), 0) AS total
                FROM (
                    SELECT r.id,
                           SUM(rl.quantity*rl.unit_price)
                               - r.discount_amount + r.vat_amount AS return_total
                    FROM invoice_returns r
                    JOIN invoice_return_lines rl ON rl.return_id=r.id
                    WHERE r.invoice_id=? AND r.status='posted'
                    GROUP BY r.id
                )
                """,
                (returned["invoice_id"],),
            ).fetchone()["total"]
            already_refunded = connection.execute(
                """
                SELECT COALESCE(SUM(rp.amount), 0) AS amount
                FROM invoice_returns r
                JOIN invoice_return_payments rp ON rp.return_id=r.id
                WHERE r.invoice_id=?
                """,
                (returned["invoice_id"],),
            ).fetchone()["amount"]
            available_credit = max(
                0,
                invoice_paid + invoice_returned
                - invoice_summary["total"] - already_refunded,
            )
            if amount > return_total - paid or amount > available_credit:
                raise AccountingError(
                    "مبلغ از ماندهٔ برگشت یا اعتبار قابل‌استرداد بیشتر است."
                )
            account = connection.execute(
                "SELECT category, name FROM accounts WHERE code=?",
                (settlement_account_code,),
            ).fetchone()
            if (
                account is None
                or account["category"] != "asset"
                or not (
                    settlement_account_code.startswith(("1001", "1002", "1003"))
                    or any(keyword in account["name"] for keyword in ("صندوق", "بانک", "تنخواه"))
                )
            ):
                raise AccountingError("حساب تسویه باید صندوق، بانک یا تنخواه باشد.")
            if returned["invoice_type"] == "sale":
                voucher_lines = [
                    VoucherLine("1101", amount, 0, returned["party_id"]),
                    VoucherLine(settlement_account_code, 0, amount),
                ]
                description = f"استرداد وجه بابت برگشت فروش شماره {return_id}"
            else:
                voucher_lines = [
                    VoucherLine(settlement_account_code, amount, 0),
                    VoucherLine("2001", 0, amount, returned["party_id"]),
                ]
                description = f"دریافت وجه بابت برگشت خرید شماره {return_id}"
            voucher_id = self._create_voucher(connection, date, description, voucher_lines)
            cursor = connection.execute(
                """
                INSERT INTO invoice_return_payments
                (return_id, date, amount, settlement_account_code, voucher_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (return_id, date, amount, settlement_account_code, voucher_id),
            )
            return int(cursor.lastrowid)

    def invoice_returns(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT r.*, i.invoice_type, p.name AS party_name,
                       COALESCE(SUM(rl.quantity*rl.unit_price), 0) AS subtotal,
                       COALESCE(SUM(rl.quantity*rl.unit_price), 0)
                           - r.discount_amount + r.vat_amount AS total,
                       COALESCE(payments.paid, 0) AS paid,
                       COALESCE(SUM(rl.quantity*rl.unit_price), 0)
                           - r.discount_amount + r.vat_amount
                           - COALESCE(payments.paid, 0) AS remaining
                FROM invoice_returns r
                JOIN invoices i ON i.id=r.invoice_id
                JOIN parties p ON p.id=i.party_id
                LEFT JOIN invoice_return_lines rl ON rl.return_id=r.id
                LEFT JOIN (
                    SELECT return_id, SUM(amount) AS paid
                    FROM invoice_return_payments GROUP BY return_id
                ) payments ON payments.return_id=r.id
                GROUP BY r.id ORDER BY r.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def invoices(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT i.*, p.name AS party_name,
                       COALESCE(SUM(l.quantity * l.unit_price), 0) AS subtotal,
                       COALESCE(SUM(l.quantity * l.unit_price), 0)
                           - i.discount_amount + i.vat_amount AS total,
                       COALESCE(payments.paid, 0) AS paid,
                       COALESCE(SUM(l.quantity * l.unit_price), 0)
                           - i.discount_amount + i.vat_amount
                           - COALESCE(payments.paid, 0)
                           - COALESCE(returns.returned, 0)
                           + COALESCE(return_payments.paid, 0) AS remaining
                FROM invoices i
                JOIN parties p ON p.id=i.party_id
                LEFT JOIN invoice_lines l ON l.invoice_id=i.id
                LEFT JOIN (
                    SELECT invoice_id, SUM(amount) AS paid
                    FROM invoice_payments
                    GROUP BY invoice_id
                ) payments ON payments.invoice_id=i.id
                LEFT JOIN (
                    SELECT invoice_id, SUM(return_total) AS returned
                    FROM (
                        SELECT r.invoice_id, r.id,
                               SUM(rl.quantity*rl.unit_price)
                                   - r.discount_amount + r.vat_amount AS return_total
                        FROM invoice_returns r
                        JOIN invoice_return_lines rl ON rl.return_id=r.id
                        WHERE r.status='posted'
                        GROUP BY r.id
                    )
                    GROUP BY invoice_id
                ) returns ON returns.invoice_id=i.id
                LEFT JOIN (
                    SELECT r.invoice_id, SUM(rp.amount) AS paid
                    FROM invoice_returns r
                    JOIN invoice_return_payments rp ON rp.return_id=r.id
                    GROUP BY r.invoice_id
                ) return_payments ON return_payments.invoice_id=i.id
                GROUP BY i.id
                ORDER BY i.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def vouchers(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT v.id, v.date, v.description,
                       COALESCE(SUM(l.debit), 0) AS total
                FROM vouchers v
                LEFT JOIN voucher_lines l ON l.voucher_id = v.id
                GROUP BY v.id
                ORDER BY v.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_voucher(self, voucher_id: int) -> None:
        with self._connection() as connection:
            voucher = connection.execute(
                "SELECT id, date FROM vouchers WHERE id=?", (voucher_id,)
            ).fetchone()
            if voucher is None:
                raise AccountingError("سند انتخاب‌شده یافت نشد.")
            self._ensure_fiscal_date_open(connection, voucher["date"])
            if connection.execute(
                """
                SELECT 1 FROM invoices
                WHERE voucher_id=?
                UNION ALL
                SELECT 1 FROM invoice_payments
                WHERE voucher_id=?
                UNION ALL
                SELECT 1 FROM invoice_returns
                WHERE voucher_id=?
                UNION ALL
                SELECT 1 FROM invoice_return_payments
                WHERE voucher_id=?
                LIMIT 1
                """,
                (voucher_id, voucher_id, voucher_id, voucher_id),
            ).fetchone():
                raise AccountingError(
                    "سند خودکار فاکتور، برگشت یا تسویه را نمی‌توان از این بخش حذف کرد."
                )
            if connection.execute(
                """
                SELECT 1
                FROM voucher_lines vl
                JOIN bank_statement_lines bsl
                    ON bsl.matched_voucher_line_id=vl.id
                WHERE vl.voucher_id=?
                LIMIT 1
                """,
                (voucher_id,),
            ).fetchone():
                raise AccountingError(
                    "این سند با صورت‌حساب بانکی تطبیق داده شده و قابل حذف نیست."
                )
            if connection.execute(
                """
                SELECT 1
                FROM voucher_lines vl
                JOIN bank_reconciliations br
                    ON br.account_code=vl.account_code
                   AND br.period_start < ?
                   AND br.statement_date >= ?
                WHERE vl.voucher_id=?
                LIMIT 1
                """,
                (voucher["date"], voucher["date"], voucher_id),
            ).fetchone():
                raise AccountingError(
                    "این سند در بازهٔ مغایرت‌گیری بانکی قرار دارد؛ ابتدا وضعیت مغایرت‌گیری را بررسی کنید."
                )
            connection.execute("DELETE FROM vouchers WHERE id=?", (voucher_id,))

    def trial_balance(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT a.code, a.name, a.category,
                       COALESCE(SUM(l.debit), 0) AS debit_sum,
                       COALESCE(SUM(l.credit), 0) AS credit_sum
                FROM accounts a
                LEFT JOIN voucher_lines l ON l.account_code = a.code
                GROUP BY a.code, a.name, a.category
                ORDER BY a.code
                """
            ).fetchall()
        result = []
        for row in rows:
            net = row["debit_sum"] - row["credit_sum"]
            result.append(
                {
                    "code": row["code"],
                    "name": row["name"],
                    "category": row["category"],
                    "debit": max(net, 0),
                    "credit": max(-net, 0),
                }
            )
        return result

    def financial_summary(self) -> dict[str, int]:
        balances = self.trial_balance()
        net_income = sum(
            row["credit"] - row["debit"]
            for row in balances
            if row["category"] == "revenue"
        ) - sum(
            row["debit"] - row["credit"]
            for row in balances
            if row["category"] == "expense"
        )
        assets = sum(
            row["debit"] - row["credit"]
            for row in balances
            if row["category"] == "asset"
        )
        liabilities = sum(
            row["credit"] - row["debit"]
            for row in balances
            if row["category"] == "liability"
        )
        equity = sum(
            row["credit"] - row["debit"]
            for row in balances
            if row["category"] == "equity"
        )
        return {
            "revenue": sum(
                row["credit"] - row["debit"]
                for row in balances
                if row["category"] == "revenue"
            ),
            "expenses": sum(
                row["debit"] - row["credit"]
                for row in balances
                if row["category"] == "expense"
            ),
            "net_income": net_income,
            "assets": assets,
            "liabilities": liabilities,
            "equity": equity + net_income,
        }

    @staticmethod
    def _validate_report_period(period_start: str, period_end: str) -> None:
        AccountingBook._validate_jalali_date(period_start, "تاریخ شروع گزارش")
        AccountingBook._validate_jalali_date(period_end, "تاریخ پایان گزارش")
        if period_start > period_end:
            raise AccountingError("تاریخ شروع گزارش نباید پس از تاریخ پایان باشد.")

    def account_ledger(
        self, account_code: str, period_start: str, period_end: str
    ) -> dict:
        self._validate_report_period(period_start, period_end)
        with self._connection() as connection:
            account = connection.execute(
                """
                SELECT code, name, normal_side FROM accounts WHERE code=?
                """,
                (account_code,),
            ).fetchone()
            if account is None:
                raise AccountingError("سرفصل انتخاب‌شده برای دفتر کل یافت نشد.")
            opening_totals = connection.execute(
                """
                SELECT COALESCE(SUM(l.debit), 0) AS debit,
                       COALESCE(SUM(l.credit), 0) AS credit
                FROM voucher_lines l
                JOIN vouchers v ON v.id=l.voucher_id
                WHERE l.account_code=? AND v.date < ?
                """,
                (account_code, period_start),
            ).fetchone()
            opening_balance = (
                opening_totals["debit"] - opening_totals["credit"]
                if account["normal_side"] == "debit"
                else opening_totals["credit"] - opening_totals["debit"]
            )
            rows = connection.execute(
                """
                SELECT v.id AS voucher_id, v.date, v.description,
                       l.debit, l.credit, p.name AS party_name
                FROM voucher_lines l
                JOIN vouchers v ON v.id=l.voucher_id
                LEFT JOIN parties p ON p.id=l.party_id
                WHERE l.account_code=? AND v.date BETWEEN ? AND ?
                ORDER BY v.date, v.id, l.id
                """,
                (account_code, period_start, period_end),
            ).fetchall()
        balance = opening_balance
        entries = []
        for row in rows:
            movement = (
                row["debit"] - row["credit"]
                if account["normal_side"] == "debit"
                else row["credit"] - row["debit"]
            )
            balance += movement
            entries.append({**dict(row), "balance": balance})
        return {
            "account_code": account["code"],
            "account_name": account["name"],
            "normal_side": account["normal_side"],
            "period_start": period_start,
            "period_end": period_end,
            "opening_balance": opening_balance,
            "period_debit": sum(row["debit"] for row in rows),
            "period_credit": sum(row["credit"] for row in rows),
            "closing_balance": balance,
            "entries": entries,
        }

    def party_ledger(
        self, party_id: int, period_start: str, period_end: str
    ) -> dict:
        self._validate_report_period(period_start, period_end)
        with self._connection() as connection:
            party = connection.execute(
                "SELECT id, name, party_type FROM parties WHERE id=?",
                (party_id,),
            ).fetchone()
            if party is None:
                raise AccountingError("طرف حساب انتخاب‌شده یافت نشد.")
            account_code = "1101" if party["party_type"] == "customer" else "2001"
            normal_side = "debit" if party["party_type"] == "customer" else "credit"
            opening_totals = connection.execute(
                """
                SELECT COALESCE(SUM(l.debit), 0) AS debit,
                       COALESCE(SUM(l.credit), 0) AS credit
                FROM voucher_lines l
                JOIN vouchers v ON v.id=l.voucher_id
                WHERE l.party_id=? AND l.account_code=? AND v.date < ?
                """,
                (party_id, account_code, period_start),
            ).fetchone()
            opening_balance = (
                opening_totals["debit"] - opening_totals["credit"]
                if normal_side == "debit"
                else opening_totals["credit"] - opening_totals["debit"]
            )
            rows = connection.execute(
                """
                SELECT v.id AS voucher_id, v.date, v.description,
                       l.account_code, l.debit, l.credit
                FROM voucher_lines l
                JOIN vouchers v ON v.id=l.voucher_id
                WHERE l.party_id=? AND l.account_code=? AND v.date BETWEEN ? AND ?
                ORDER BY v.date, v.id, l.id
                """,
                (party_id, account_code, period_start, period_end),
            ).fetchall()
        balance = opening_balance
        entries = []
        for row in rows:
            movement = (
                row["debit"] - row["credit"]
                if normal_side == "debit"
                else row["credit"] - row["debit"]
            )
            balance += movement
            entries.append({**dict(row), "balance": balance})
        return {
            "party_id": party["id"],
            "party_name": party["name"],
            "party_type": party["party_type"],
            "account_code": account_code,
            "normal_side": normal_side,
            "period_start": period_start,
            "period_end": period_end,
            "opening_balance": opening_balance,
            "period_debit": sum(row["debit"] for row in rows),
            "period_credit": sum(row["credit"] for row in rows),
            "closing_balance": balance,
            "entries": entries,
        }

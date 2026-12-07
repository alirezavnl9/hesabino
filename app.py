"""Tkinter desktop interface for Hesabino."""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse

from accounting import AccountingBook, AccountingError, VoucherLine
from calculations import (
    break_even_units,
    payroll_calculation_1405,
    straight_line_depreciation,
    vat_calculation,
)
from tax_sources import ALLOWED_SOURCE_DOMAINS, fetch_tax_sources
from official_rates import (
    ECB_RATES_URL,
    ReferenceRates,
    fetch_reference_rates,
)

APP_VERSION = "0.14.3"
UI_COLORS = {
    "background": "#eff5f2",
    "surface": "#ffffff",
    "surface_alt": "#e2eeea",
    "surface_border": "#c8d9d3",
    "text": "#173641",
    "muted": "#596f6b",
    "nav": "#0d3540",
    "nav_hover": "#164b50",
    "nav_text": "#d8e8e2",
    "nav_muted": "#99bdb4",
    "accent": "#167d7a",
    "accent_hover": "#10635e",
    "accent_soft": "#e2efea",
    "selection": "#cfe5dd",
    "table_heading": "#dce9e4",
    "footer": "#e2ece8",
    "disabled": "#879b96",
    "saffron": "#94620a",
    "vermilion": "#b5473e",
    "positive": "#177354",
    "warning": "#94620a",
}

NAVIGATION_COMPACT_BREAKPOINT = 900
DASHBOARD_COMPACT_BREAKPOINT = 1050
FORMS_COMPACT_BREAKPOINT = 1100
INTERNAL_DIALOG_STACK_BREAKPOINT = 620

JALALI_MONTH_NAMES = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)
JALALI_WEEKDAYS = ("ش", "ی", "د", "س", "چ", "پ", "ج")


def gregorian_to_jalali(value: date) -> tuple[int, int, int]:
    gregorian_year = value.year - 1600
    gregorian_month = value.month - 1
    gregorian_day = value.day - 1
    gregorian_month_days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    day_number = (
        365 * gregorian_year
        + (gregorian_year + 3) // 4
        - (gregorian_year + 99) // 100
        + (gregorian_year + 399) // 400
    )
    for month_index in range(gregorian_month):
        day_number += gregorian_month_days[month_index]
    if gregorian_month > 1 and (
        value.year % 4 == 0
        and (value.year % 100 != 0 or value.year % 400 == 0)
    ):
        day_number += 1
    day_number += gregorian_day

    jalali_day_number = day_number - 79
    year_cycles, jalali_day_number = divmod(jalali_day_number, 12053)
    jalali_year = 979 + 33 * year_cycles + 4 * (jalali_day_number // 1461)
    jalali_day_number %= 1461
    if jalali_day_number >= 366:
        jalali_year += (jalali_day_number - 1) // 365
        jalali_day_number = (jalali_day_number - 1) % 365
    if jalali_day_number < 186:
        jalali_month = 1 + jalali_day_number // 31
        jalali_day = 1 + jalali_day_number % 31
    else:
        jalali_month = 7 + (jalali_day_number - 186) // 30
        jalali_day = 1 + (jalali_day_number - 186) % 30
    return jalali_year, jalali_month, jalali_day


def jalali_month_calendar(
    today: date,
) -> tuple[int, int, int, tuple[int | None, ...]]:
    jalali_year, jalali_month, jalali_day = gregorian_to_jalali(today)
    month_start = today - timedelta(days=jalali_day - 1)
    first_weekday = (month_start.weekday() + 2) % 7
    if jalali_month <= 6:
        days_in_month = 31
    elif jalali_month <= 11:
        days_in_month = 30
    else:
        days_in_month = 29
        for candidate_length in (29, 30):
            next_month = month_start + timedelta(days=candidate_length)
            if gregorian_to_jalali(next_month)[:2] != (
                jalali_year,
                jalali_month,
            ):
                days_in_month = candidate_length
                break
    cells: list[int | None] = [None] * first_weekday
    cells.extend(range(1, days_in_month + 1))
    cells.extend([None] * (42 - len(cells)))
    return jalali_year, jalali_month, jalali_day, tuple(cells)


def persian_digits(value: int | str) -> str:
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def is_trusted_source_url(source_url: str) -> bool:
    try:
        parsed = urlparse(source_url)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        return False
    return hostname == "www.ecb.europa.eu" or any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in ALLOWED_SOURCE_DOMAINS
    )


def scrollbar_needed(first: str | float, last: str | float) -> bool:
    return float(first) > 0.0 or float(last) < 1.0


def fit_window_dimensions(
    screen_width: int,
    screen_height: int,
    preferred_width: int,
    preferred_height: int,
    minimum_width: int,
    minimum_height: int,
    margin: int = 48,
) -> tuple[int, int, int, int]:
    available_width = max(1, screen_width - margin)
    available_height = max(1, screen_height - margin)
    width = min(preferred_width, available_width)
    height = min(preferred_height, available_height)
    return (
        width,
        height,
        min(minimum_width, width),
        min(minimum_height, height),
    )


def responsive_button_columns(
    owner_width: int,
    available_width: int,
    minimum_button_width: int,
    item_count: int,
    wide_columns: int,
    compact_columns: int | None = None,
) -> int:
    if item_count <= 0:
        return 0
    if owner_width < NAVIGATION_COMPACT_BREAKPOINT:
        preferred_columns = compact_columns or min(2, item_count)
    elif owner_width < FORMS_COMPACT_BREAKPOINT:
        preferred_columns = compact_columns or 2
    else:
        preferred_columns = wide_columns
    fitting_columns = max(
        1, available_width // max(1, minimum_button_width)
    )
    return min(
        item_count,
        max(1, preferred_columns),
        fitting_columns,
    )


def responsive_layout_state(width: int) -> tuple[bool, bool, bool]:
    return (
        width < NAVIGATION_COMPACT_BREAKPOINT,
        width < DASHBOARD_COMPACT_BREAKPOINT,
        width < FORMS_COMPACT_BREAKPOINT,
    )


def rial(value: int) -> str:
    return f"{value:,.0f} ریال"


def signed_rial(value: int) -> str:
    return f"{value:+,} ریال"


def parse_amount(value: str, field_name: str) -> int:
    try:
        amount = int(_normalize_numeric_text(value))
    except ValueError as error:
        raise ValueError(f"{field_name} را به صورت عدد صحیح وارد کنید.") from error
    if amount < 0:
        raise ValueError(f"{field_name} نمی‌تواند منفی باشد.")
    return amount


def parse_signed_amount(value: str, field_name: str) -> int:
    try:
        return int(_normalize_numeric_text(value))
    except ValueError as error:
        raise ValueError(f"{field_name} را به صورت عدد صحیح وارد کنید.") from error


def _normalize_numeric_text(value: str) -> str:
    normalized = value.translate(
        str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    )
    return (
        normalized.replace(",", "")
        .replace("٬", "")
        .replace("،", "")
        .replace(" ", "")
        .strip()
    )


def parse_rate(value: str, field_name: str) -> Decimal:
    try:
        rate = Decimal(_normalize_numeric_text(value))
    except InvalidOperation as error:
        raise ValueError(f"{field_name} را به صورت عدد وارد کنید.") from error
    if not rate.is_finite() or rate < 0:
        raise ValueError(f"{field_name} باید عددی نامنفی باشد.")
    return rate


def format_numeric_input(value: str, cursor_position: int | None = None) -> tuple[str, int | None]:
    if not value:
        return value, cursor_position
    parts = value.split(".")
    if len(parts) > 2:
        return value, cursor_position
    sign = "-" if parts[0].startswith("-") else ""
    integer_part = parts[0][len(sign):]
    if any(
        not (character.isdecimal() or character in ",٬،")
        for character in integer_part
    ) or (len(parts) == 2 and any(not character.isdecimal() for character in parts[1])):
        return value, cursor_position

    integer_digits = "".join(
        character for character in integer_part if character.isdecimal()
    )
    grouped_integer = sign
    for index, character in enumerate(integer_digits):
        if index and (len(integer_digits) - index) % 3 == 0:
            grouped_integer += ","
        grouped_integer += character
    formatted = grouped_integer
    if len(parts) == 2:
        formatted += "." + parts[1]
    if cursor_position is None:
        return formatted, None

    cursor_position = max(0, min(cursor_position, len(value)))
    dot_position = value.find(".")
    if dot_position >= 0 and cursor_position > dot_position:
        decimal_digits_before_cursor = sum(
            character.isdecimal()
            for character in value[dot_position + 1:cursor_position]
        )
        new_cursor_position = len(grouped_integer) + 1 + decimal_digits_before_cursor
    else:
        integer_digits_before_cursor = sum(
            character.isdecimal() for character in value[:cursor_position]
        )
        seen_digits = 0
        new_cursor_position = len(sign)
        for index, character in enumerate(grouped_integer[len(sign):], start=len(sign)):
            if character.isdecimal():
                seen_digits += 1
                new_cursor_position = index + 1
                if seen_digits == integer_digits_before_cursor:
                    break
        if integer_digits_before_cursor == 0:
            new_cursor_position = len(sign)
    return formatted, new_cursor_position


def database_path() -> Path:
    if getattr(sys, "frozen", False):
        executable_directory = Path(sys.executable).resolve().parent
        if (executable_directory / "portable.flag").is_file():
            return executable_directory / "data" / "hesabyar.sqlite3"
    local_app_data = os.environ.get("LOCALAPPDATA")
    data_directory = Path(local_app_data) if local_app_data else Path.home()
    return data_directory / "HesabYar" / "hesabyar.sqlite3"


def resource_path(relative_path: str) -> Path:
    bundle_directory = Path(
        getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    )
    return bundle_directory / relative_path


class HesabinoApp:
    def __init__(self, root: tk.Tk, book: AccountingBook):
        self.root = root
        self.book = book
        self._ui_callback_queue = queue.Queue()
        self._online_request_in_progress: set[str] = set()
        self._online_source_status: dict[str, tuple[str, str]] = {}
        self.pending_lines: list[VoucherLine] = []
        self.accounts_by_label: dict[str, str] = {}
        self.parties_by_label: dict[str, int] = {}
        self.responsive_button_groups = []
        self.responsive_wrap_labels = {}
        self.active_section_pages = {}
        self.root.title(f"حسابینو | نسخهٔ {APP_VERSION}")
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width, height, min_width, min_height = fit_window_dimensions(
            screen_width, screen_height, 1260, 840, 760, 560, margin=64
        )
        self.root.geometry(
            f"{width}x{height}+"
            f"{max(0, (screen_width - width) // 2)}+"
            f"{max(0, (screen_height - height) // 2)}"
        )
        self.root.minsize(min_width, min_height)
        self.root.configure(bg=UI_COLORS["background"])
        self.root.option_add("*Font", ("Segoe UI", 10))
        self.logo_image = tk.PhotoImage(
            file=str(resource_path("assets/hesabino_logo.png"))
        ).subsample(12, 12)
        self.root.iconphoto(True, self.logo_image)
        self._configure_style()
        self._build_ui()
        self.refresh_all()

    def _bind_numeric_formatting(self, entry):
        def reformat(_event=None):
            original = entry.get()
            try:
                cursor_position = entry.index(tk.INSERT)
            except tk.TclError:
                return
            formatted, new_cursor_position = format_numeric_input(
                original, cursor_position
            )
            if formatted != original:
                entry.delete(0, tk.END)
                entry.insert(0, formatted)
            if new_cursor_position is not None:
                entry.icursor(new_cursor_position)

        entry.bind("<KeyRelease>", reformat, add="+")
        entry.bind("<FocusOut>", reformat, add="+")
        return entry

    def _amount_entry(self, parent, **options):
        return self._bind_numeric_formatting(ttk.Entry(parent, **options))

    def _configure_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TFrame",
            background=UI_COLORS["background"],
        )
        style.configure(
            "Card.TFrame",
            background=UI_COLORS["surface"],
            borderwidth=1,
            relief="solid",
            bordercolor=UI_COLORS["surface_border"],
        )
        style.configure(
            "CardContent.TFrame",
            background=UI_COLORS["surface"],
            borderwidth=0,
        )
        style.configure("Nav.TFrame", background=UI_COLORS["nav"])
        style.configure(
            "TLabel",
            background=UI_COLORS["background"],
            foreground=UI_COLORS["text"],
            font=("Tahoma", 10),
        )
        style.configure(
            "Card.TLabel",
            background=UI_COLORS["surface"],
            foreground=UI_COLORS["text"],
        )
        style.configure(
            "Title.TLabel",
            font=("Tahoma", 20, "bold"),
            foreground=UI_COLORS["nav"],
        )
        style.configure(
            "SubTitle.TLabel",
            font=("Tahoma", 12, "bold"),
            foreground=UI_COLORS["nav"],
        )
        style.configure(
            "MetricValue.TLabel",
            background=UI_COLORS["surface"],
            foreground=UI_COLORS["accent"],
            font=("Tahoma", 17, "bold"),
        )
        style.configure(
            "CardMuted.TLabel",
            background=UI_COLORS["surface"],
            foreground=UI_COLORS["muted"],
        )
        style.configure(
            "Muted.TLabel",
            background=UI_COLORS["background"],
            foreground=UI_COLORS["muted"],
        )
        style.configure(
            "TButton",
            padding=(10, 8),
            font=("Tahoma", 9),
            background=UI_COLORS["surface_alt"],
            foreground=UI_COLORS["text"],
            borderwidth=1,
            focuscolor=UI_COLORS["accent"],
        )
        style.map(
            "TButton",
            background=[
                ("disabled", UI_COLORS["background"]),
                ("pressed", UI_COLORS["selection"]),
                ("active", UI_COLORS["accent_soft"]),
            ],
            foreground=[("disabled", UI_COLORS["disabled"])],
        )
        style.configure(
            "TEntry",
            padding=(8, 7),
            fieldbackground=UI_COLORS["surface"],
            bordercolor=UI_COLORS["surface_border"],
        )
        style.configure(
            "TCombobox",
            padding=(8, 6),
            fieldbackground=UI_COLORS["surface"],
            bordercolor=UI_COLORS["surface_border"],
        )
        style.configure("TCheckbutton", padding=(4, 3))
        style.configure(
            "Primary.TButton",
            background=UI_COLORS["accent"],
            foreground="white",
            padding=(12, 9),
            borderwidth=1,
            font=("Tahoma", 9, "bold"),
            focuscolor="white",
        )
        style.map(
            "Primary.TButton",
            background=[
                ("active", UI_COLORS["accent_hover"]),
                ("pressed", UI_COLORS["nav"]),
            ],
        )
        style.configure(
            "Treeview",
            rowheight=27,
            font=("Tahoma", 9),
            fieldbackground=UI_COLORS["surface"],
            background=UI_COLORS["surface"],
            foreground=UI_COLORS["text"],
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            font=("Tahoma", 9, "bold"),
            background=UI_COLORS["table_heading"],
            foreground=UI_COLORS["nav"],
            relief="flat",
            padding=(6, 5),
        )
        style.map(
            "Treeview",
            background=[("selected", UI_COLORS["selection"])],
            foreground=[("selected", UI_COLORS["nav"])],
        )
        style.configure(
            "TNotebook",
            background=UI_COLORS["background"],
            borderwidth=0,
        )
        style.configure(
            "TNotebook.Tab",
            padding=(13, 9),
            font=("Tahoma", 9),
            background=UI_COLORS["surface_alt"],
            foreground=UI_COLORS["text"],
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", UI_COLORS["accent"])],
            foreground=[("selected", "white")],
        )
        style.configure(
            "CalendarBand.TFrame",
            background=UI_COLORS["surface"],
            borderwidth=1,
            relief="solid",
            bordercolor=UI_COLORS["surface_border"],
        )
        style.configure(
            "MetricCell.TFrame",
            background=UI_COLORS["surface"],
            borderwidth=0,
        )
        style.configure(
            "CalendarWeekday.TLabel",
            background=UI_COLORS["background"],
            foreground=UI_COLORS["muted"],
            font=("Tahoma", 8, "bold"),
        )
        style.configure(
            "CalendarDay.TLabel",
            background=UI_COLORS["surface_alt"],
            foreground=UI_COLORS["text"],
            font=("Tahoma", 9),
        )
        style.configure(
            "CalendarToday.TLabel",
            background=UI_COLORS["accent"],
            foreground="white",
            font=("Tahoma", 9, "bold"),
        )
        style.configure(
            "CalendarEmpty.TLabel",
            background=UI_COLORS["surface"],
        )
        style.configure(
            "Positive.TLabel",
            foreground=UI_COLORS["positive"],
        )
        style.configure(
            "Warning.TLabel",
            foreground=UI_COLORS["warning"],
        )

    def _build_ui(self):
        self.root.option_add("*Entry.justify", "right")
        self.root.option_add("*Combobox.justify", "right")
        self.root.option_add("*Treeview.justify", "right")
        self.root.configure(bg=UI_COLORS["background"])
        shell = ttk.Frame(self.root)
        shell.pack(fill="both", expand=True)

        header = tk.Frame(shell, bg=UI_COLORS["surface"], height=64)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        tk.Label(header, image=self.logo_image, bg=UI_COLORS["surface"]).pack(
            side="right", padx=(0, 18), pady=4
        )
        brand = tk.Frame(header, bg=UI_COLORS["surface"])
        brand.pack(side="right", anchor="e", pady=15)
        tk.Label(
            brand, text="حسابینو", bg=UI_COLORS["surface"], fg=UI_COLORS["nav"],
            font=("Tahoma", 15, "bold"), anchor="e",
        ).pack(anchor="e")
        tk.Label(
            brand,             text="دفتر مالی شما", bg=UI_COLORS["surface"],
            fg=UI_COLORS["muted"],
            font=("Tahoma", 9), anchor="e",
        ).pack(anchor="e")
        self.page_title_var = tk.StringVar(value="نمای کلی")
        self.page_title_label = tk.Label(
            header, textvariable=self.page_title_var,
            bg=UI_COLORS["surface"], fg=UI_COLORS["text"],
            font=("Tahoma", 12, "bold"), anchor="e",
        )
        self.page_title_label.pack(side="right", padx=24)
        self.header_badge = tk.Label(
            header, text="ریال  •  دادهٔ محلی",
            bg=UI_COLORS["accent_soft"], fg=UI_COLORS["accent"],
            font=("Tahoma", 9, "bold"), padx=12, pady=5,
        )
        self.header_badge.pack(side="left", padx=24)
        self.backup_button = ttk.Button(
            header,
            text="پشتیبان‌گیری",
            command=self.backup_database,
        )
        self.backup_button.pack(side="left", padx=(0, 12))

        body = ttk.Frame(shell)
        body.pack(fill="both", expand=True)
        nav = tk.Frame(body, bg=UI_COLORS["nav"], width=238)
        nav.pack(side="right", fill="y")
        nav.pack_propagate(False)
        self.nav_frame = nav
        self.nav_header_label = tk.Label(
            nav,
            text="بخش‌های برنامه",
            bg=UI_COLORS["nav"],
            fg=UI_COLORS["nav_muted"],
            font=("Tahoma", 9, "bold"), anchor="e",
        )
        self.nav_header_label.pack(fill="x", padx=12, pady=(12, 6))

        workspace = ttk.Frame(body, padding=8)
        workspace.pack(side="left", fill="both", expand=True)
        self.workspace = workspace
        self.workspace_tabs_frame = tk.Frame(
            workspace, bg=UI_COLORS["background"], height=48
        )
        self.workspace_tabs_frame.pack(side="top", fill="x", pady=(0, 6))
        self.workspace_tabs_frame.pack_propagate(False)
        self.workspace_tabs_canvas = tk.Canvas(
            self.workspace_tabs_frame,
            height=38,
            highlightthickness=0,
            background=UI_COLORS["background"],
            borderwidth=0,
        )
        self.workspace_tabs_scrollbar = ttk.Scrollbar(
            self.workspace_tabs_frame,
            orient="horizontal",
            command=self.workspace_tabs_canvas.xview,
        )
        self.workspace_tabs_canvas.configure(
            xscrollcommand=self.workspace_tabs_scrollbar.set
        )
        self.workspace_tabs_canvas.pack(side="top", fill="both", expand=True)
        self.workspace_tabs_scrollbar.pack(side="bottom", fill="x")
        self.workspace_tabs_inner = tk.Frame(
            self.workspace_tabs_canvas, bg=UI_COLORS["background"]
        )
        self.workspace_tabs_window = self.workspace_tabs_canvas.create_window(
            (0, 0), window=self.workspace_tabs_inner, anchor="nw"
        )
        self.workspace_tabs_inner.bind(
            "<Configure>", self._on_workspace_tabs_content_resize
        )
        self.workspace_canvas = tk.Canvas(
            workspace,
            highlightthickness=0,
            background=UI_COLORS["background"],
            borderwidth=0,
        )
        self.workspace_scrollbar_track = ttk.Frame(workspace, width=12)
        self.workspace_scrollbar_track.pack(side="left", fill="y")
        self.workspace_scrollbar_track.pack_propagate(False)
        self.workspace_scrollbar = ttk.Scrollbar(
            self.workspace_scrollbar_track,
            orient="vertical",
            command=self.workspace_canvas.yview,
        )
        self.workspace_scrollbar.place(relx=0, rely=0, relheight=1, width=12)
        self.workspace_scrollbar.place_forget()
        self.workspace_canvas.configure(
            yscrollcommand=self._set_workspace_scrollbar
        )
        self.active_workspace_tab = None
        self.workspace_canvas.pack(side="right", fill="both", expand=True)
        self.workspace_pages = ttk.Frame(self.workspace_canvas)
        self.workspace_window = self.workspace_canvas.create_window(
            (0, 0), window=self.workspace_pages, anchor="nw"
        )
        self.workspace_canvas.bind(
            "<Configure>", self._on_workspace_canvas_resize
        )
        self.workspace_pages.bind(
            "<Configure>", lambda _event: self._schedule_workspace_sync()
        )
        self.root.bind_all("<MouseWheel>", self._on_workspace_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_workspace_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_workspace_mousewheel, add="+")
        self.dashboard_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.voucher_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.report_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.accounts_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.calculator_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.parties_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.inventory_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.invoices_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.bank_reconciliation_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.checks_tab = ttk.Frame(self.workspace_pages, padding=8)
        self.online_sources_tab = ttk.Frame(self.workspace_pages, padding=8)
        for page in (
            self.dashboard_tab,
            self.voucher_tab,
            self.report_tab,
            self.accounts_tab,
            self.calculator_tab,
            self.parties_tab,
            self.inventory_tab,
            self.invoices_tab,
            self.bank_reconciliation_tab,
            self.checks_tab,
            self.online_sources_tab,
        ):
            page.place(relx=0, rely=0, relwidth=1, relheight=1)

        nav_items = (
            (self.dashboard_tab, "نمای کلی"),
            (self.voucher_tab, "اسناد حسابداری"),
            (self.report_tab, "گزارش‌ها"),
            (self.accounts_tab, "سرفصل‌ها"),
            (self.parties_tab, "طرف‌های حساب"),
            (self.inventory_tab, "کالا و خدمات"),
            (self.invoices_tab, "فروش و خرید"),
            (self.bank_reconciliation_tab, "مغایرت‌گیری بانکی"),
            (self.checks_tab, "مدیریت چک"),
            (self.online_sources_tab, "منابع رسمی"),
            (self.calculator_tab, "محاسبات"),
        )
        self.nav_items = nav_items
        self._build_navigation_groups(nav)
        self.nav_compact_titles = {
            "نمای کلی": "نما",
            "اسناد حسابداری": "سند",
            "گزارش‌ها": "گزارش",
            "سرفصل‌ها": "حساب",
            "طرف‌های حساب": "طرف",
            "کالا و خدمات": "کالا",
            "فروش و خرید": "فاکتور",
            "مغایرت‌گیری بانکی": "بانک",
            "مدیریت چک": "چک",
            "منابع رسمی": "منبع",
            "محاسبات": "ابزار",
        }
        self.workspace_tab_titles = {
            self.dashboard_tab: "نمای کلی",
            self.voucher_tab: "سندها",
            self.report_tab: "گزارش‌ها",
            self.accounts_tab: "حساب‌ها",
            self.calculator_tab: "محاسبات",
            self.parties_tab: "طرف‌حساب",
            self.inventory_tab: "کالا و خدمات",
            self.invoices_tab: "فاکتورها",
            self.bank_reconciliation_tab: "مغایرت بانکی",
            self.checks_tab: "چک‌ها",
            self.online_sources_tab: "منابع رسمی",
        }
        self.open_workspace_tabs = []
        self.workspace_tab_widgets = {}

        self._build_dashboard()
        self._build_vouchers()
        self._build_reports()
        self._build_accounts()
        self._build_parties()
        self._build_inventory()
        self._build_invoices()
        self._build_bank_reconciliation()
        self._build_checks()
        self._build_calculators()
        self._build_online_sources()
        self._capture_responsive_wrap_labels(self.workspace_pages)
        self._open_workspace_tab(self.dashboard_tab)
        self._select_workspace(self.dashboard_tab)
        self.root.bind("<Configure>", self._on_window_resize)
        self.root.after_idle(
            lambda: self._apply_responsive_layout(self.root.winfo_width())
        )
        self._schedule_workspace_sync()
        self.root.after(75, self._drain_ui_callbacks)
        footer = tk.Frame(shell, bg=UI_COLORS["footer"], height=30)
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        tk.Label(
            footer,
            text=f"نسخهٔ {APP_VERSION}",
            bg=UI_COLORS["footer"],
            fg=UI_COLORS["muted"],
            font=("Tahoma", 8),
        ).pack(side="left", padx=14)
        tk.Label(
            footer,
            text="اطلاعات روی همین دستگاه ذخیره می‌شود  •  مبالغ به ریال",
            bg=UI_COLORS["footer"],
            fg=UI_COLORS["muted"],
            font=("Tahoma", 8),
        ).pack(side="right", padx=14)

    def _build_navigation_groups(self, parent):
        groups = self._navigation_group_definitions()
        self.navigation_groups = {}
        self.navigation_group_for_tab = {}
        self.navigation_group_buttons = {}
        self.navigation_group_frames = {}
        self.navigation_group_containers = {}
        self.navigation_group_items = {}
        self.nav_buttons = []
        self.expanded_navigation_group = None
        for group_key, title, pages in groups:
            group_container = tk.Frame(parent, bg=UI_COLORS["nav"])
            group_container.pack(fill="x")
            group_button = tk.Button(
                group_container,
                text=title,
                bg=UI_COLORS["nav_hover"],
                fg=UI_COLORS["nav_text"],
                activebackground=UI_COLORS["nav_hover"],
                activeforeground="white",
                bd=0,
                relief="flat",
                highlightthickness=1,
                highlightbackground=UI_COLORS["nav"],
                highlightcolor=UI_COLORS["accent"],
                cursor="hand2",
                font=("Tahoma", 9, "bold"),
                anchor="e",
                padx=12,
                pady=7,
                command=lambda key=group_key: self._toggle_navigation_group(key),
            )
            group_button.pack(fill="x", padx=6, pady=(3, 0))
            group_frame = tk.Frame(group_container, bg=UI_COLORS["nav"])
            self.navigation_groups[group_key] = (title, pages)
            self.navigation_group_buttons[group_key] = group_button
            self.navigation_group_frames[group_key] = group_frame
            self.navigation_group_containers[group_key] = group_container
            self.navigation_group_items[group_key] = []
            for page, page_title in pages:
                button = tk.Button(
                    group_frame,
                    text=page_title,
                    bg=UI_COLORS["nav"],
                    fg=UI_COLORS["nav_text"],
                    activebackground=UI_COLORS["nav_hover"],
                    activeforeground="white",
                    bd=0,
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=UI_COLORS["nav"],
                    highlightcolor=UI_COLORS["accent"],
                    cursor="hand2",
                    font=("Tahoma", 9),
                    anchor="e",
                    justify="right",
                    wraplength=184,
                    padx=14,
                    pady=6,
                    command=lambda target=page: self._select_workspace(target),
                )
                button.pack(fill="x", padx=5, pady=1)
                self.navigation_group_items[group_key].append(button)
                self.navigation_group_for_tab[page] = group_key
                self.nav_buttons.append(button)
        self._toggle_navigation_group("daily", force=True)

    def _navigation_group_definitions(self):
        return (
            (
                "daily",
                "کارهای روزانه",
                (
                    (self.dashboard_tab, "نمای کلی"),
                    (self.voucher_tab, "اسناد حسابداری"),
                    (self.invoices_tab, "فروش و خرید"),
                    (self.checks_tab, "مدیریت چک"),
                ),
            ),
            (
                "records",
                "اطلاعات پایه",
                (
                    (self.parties_tab, "طرف‌های حساب"),
                    (self.accounts_tab, "سرفصل‌ها"),
                    (self.inventory_tab, "کالا و خدمات"),
                ),
            ),
            (
                "control",
                "گزارش و کنترل",
                (
                    (self.report_tab, "گزارش‌ها"),
                    (self.bank_reconciliation_tab, "مغایرت‌گیری بانکی"),
                ),
            ),
            (
                "tools",
                "ابزارها و منابع",
                (
                    (self.calculator_tab, "محاسبات"),
                    (self.online_sources_tab, "منابع رسمی"),
                ),
            ),
        )

    def _toggle_navigation_group(self, group_key, force=False):
        if group_key not in self.navigation_groups:
            return
        if self.expanded_navigation_group == group_key and not force:
            self.expanded_navigation_group = None
        else:
            self.expanded_navigation_group = group_key
        compact = self.root.winfo_width() < NAVIGATION_COMPACT_BREAKPOINT
        compact_titles = {
            "daily": "روزانه",
            "records": "داده‌ها",
            "control": "گزارش",
            "tools": "ابزار",
        }
        for key, (title, _pages) in self.navigation_groups.items():
            expanded = key == self.expanded_navigation_group
            header = self.navigation_group_buttons[key]
            header.configure(
                text=(
                    f"{compact_titles[key]}  {'−' if expanded else '+'}"
                    if compact
                    else f"{title}  {'−' if expanded else '+'}"
                ),
                bg=UI_COLORS["accent"] if expanded else UI_COLORS["nav_hover"],
            )
            if expanded:
                self.navigation_group_frames[key].pack(fill="x")
            else:
                self.navigation_group_frames[key].pack_forget()

    def _on_workspace_tabs_content_resize(self, _event=None):
        if not hasattr(self, "workspace_tabs_canvas"):
            return
        self.workspace_tabs_canvas.configure(
            scrollregion=self.workspace_tabs_canvas.bbox("all")
        )

    def _open_workspace_tab(self, tab):
        if tab in self.open_workspace_tabs:
            return
        title = self.workspace_tab_titles[tab]
        tab_frame = tk.Frame(
            self.workspace_tabs_inner,
            bg=UI_COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=UI_COLORS["surface_border"],
        )
        close_button = None
        if tab is not self.dashboard_tab:
            close_button = tk.Button(
                tab_frame,
                text="×",
                bg=UI_COLORS["surface_alt"],
                fg=UI_COLORS["muted"],
                activebackground=UI_COLORS["vermilion"],
                activeforeground="white",
                bd=0,
                padx=7,
                pady=4,
                font=("Tahoma", 9, "bold"),
                cursor="hand2",
                command=lambda target=tab: self._close_workspace_tab(target),
            )
            close_button.pack(side="left")
        title_button = tk.Button(
            tab_frame,
            text=title,
            bg=UI_COLORS["surface_alt"],
            fg=UI_COLORS["text"],
            activebackground=UI_COLORS["accent_soft"],
            activeforeground=UI_COLORS["nav"],
            bd=0,
            padx=10,
            pady=6,
            font=("Tahoma", 9),
            cursor="hand2",
            command=lambda target=tab: self._select_workspace(
                target, open_tab=False
            ),
        )
        title_button.pack(side="right", fill="y")
        tab_frame.pack(side="right", padx=(3, 0), pady=2)
        self.open_workspace_tabs.append(tab)
        self.workspace_tab_widgets[tab] = (
            tab_frame,
            title_button,
            close_button,
        )
        self._on_workspace_tabs_content_resize()

    def _reveal_workspace_tab(self, tab):
        tab_widgets = self.workspace_tab_widgets.get(tab)
        if tab_widgets is None:
            return
        canvas = self.workspace_tabs_canvas
        canvas.update_idletasks()
        tab_frame = tab_widgets[0]
        left = tab_frame.winfo_x()
        right = left + tab_frame.winfo_width()
        visible_left = canvas.canvasx(0)
        visible_right = visible_left + canvas.winfo_width()
        bounds = canvas.bbox("all")
        if bounds is None:
            return
        content_width = max(1, bounds[2] - bounds[0])
        if left < visible_left:
            canvas.xview_moveto(left / content_width)
        elif right > visible_right:
            canvas.xview_moveto(
                min(1, (right - canvas.winfo_width()) / content_width)
            )

    def _update_workspace_tab_styles(self):
        active = self.active_workspace_tab
        for tab, (tab_frame, title_button, close_button) in (
            self.workspace_tab_widgets.items()
        ):
            selected = tab is active
            background = (
                UI_COLORS["accent"] if selected else UI_COLORS["surface_alt"]
            )
            foreground = "white" if selected else UI_COLORS["text"]
            tab_frame.configure(
                bg=background,
                highlightbackground=(
                    UI_COLORS["accent"] if selected
                    else UI_COLORS["surface_border"]
                ),
            )
            title_button.configure(bg=background, fg=foreground)
            if close_button is not None:
                close_button.configure(
                    bg=background,
                    fg=foreground,
                )

    def _close_workspace_tab(self, tab):
        if tab is self.dashboard_tab or tab not in self.open_workspace_tabs:
            return
        closed_index = self.open_workspace_tabs.index(tab)
        tab_frame, _title_button, _close_button = self.workspace_tab_widgets.pop(
            tab
        )
        tab_frame.destroy()
        self.open_workspace_tabs.remove(tab)
        self._on_workspace_tabs_content_resize()
        if self.active_workspace_tab is tab:
            next_index = max(0, closed_index - 1)
            self._select_workspace(
                self.open_workspace_tabs[next_index], open_tab=False
            )
        else:
            self._update_workspace_tab_styles()

    def _select_workspace(self, tab, open_tab=True):
        if open_tab:
            self._open_workspace_tab(tab)
        tab.tkraise()
        self.active_workspace_tab = tab
        self.workspace_canvas.yview_moveto(0)
        selected_index = next(
            index for index, (page, _) in enumerate(self.nav_items)
            if page == tab
        )
        self.page_title_var.set(self.nav_items[selected_index][1])
        self._toggle_navigation_group(
            self.navigation_group_for_tab[tab], force=True
        )
        self._update_workspace_tab_styles()
        self._layout_navigation(self.root.winfo_width())
        self.root.after_idle(lambda: self._reveal_workspace_tab(tab))
        self._schedule_workspace_sync()

    def _on_window_resize(self, event):
        if event.widget is not self.root:
            return
        self._apply_responsive_layout(event.width)
        pending = getattr(self, "_button_layout_job", None)
        if pending is not None:
            self.root.after_cancel(pending)
        self._button_layout_job = self.root.after_idle(
            lambda: self._layout_responsive_buttons(self.root.winfo_width())
        )

    def _apply_responsive_layout(self, width):
        layout_state = responsive_layout_state(width)
        if getattr(self, "_responsive_layout_state", None) == layout_state:
            return
        self._responsive_layout_state = layout_state
        compact_nav, _compact_dashboard, compact_forms = layout_state

        self.nav_frame.configure(
            width=76 if compact_nav else (172 if compact_forms else 238)
        )
        self.workspace.configure(
            padding=8 if compact_nav else (12 if compact_forms else 18)
        )
        self.nav_header_label.configure(
            text="بخش‌ها" if compact_nav else "بخش‌های برنامه",
            anchor="center" if compact_nav else "e",
        )
        self._layout_navigation(width)
        self.header_badge.configure(
            text="ریال" if compact_nav else "ریال  •  دادهٔ محلی",
            padx=8 if compact_nav else 12,
        )
        self.backup_button.configure(
            text="پشتیبان" if compact_nav else "پشتیبان‌گیری"
        )
        self.page_title_label.configure(
            font=("Tahoma", 10 if compact_nav else 12, "bold")
        )
        self._layout_responsive_forms(width)
        self._layout_responsive_buttons(width)
        self._layout_inventory_controls(width)
        self._layout_dashboard_metrics(width)
        self._schedule_workspace_sync()

    def _layout_navigation(self, width):
        compact = width < NAVIGATION_COMPACT_BREAKPOINT
        selected_tab = self.active_workspace_tab
        for group_key, (_title, pages) in self.navigation_groups.items():
            for (tab, title), button in zip(
                pages, self.navigation_group_items[group_key]
            ):
                selected = tab is selected_tab
                button.configure(
                    text=(
                        self.nav_compact_titles[title] if compact else title
                    ),
                    bg=UI_COLORS["accent"] if selected else UI_COLORS["nav"],
                    fg="white" if selected else UI_COLORS["nav_text"],
                    font=(
                        "Tahoma",
                        8 if compact else (
                            9 if width < FORMS_COMPACT_BREAKPOINT else 10
                        ),
                        "bold" if selected else "normal",
                    ),
                    padx=4 if compact else (
                        8 if width < FORMS_COMPACT_BREAKPOINT else 12
                    ),
                    pady=6 if compact else 8,
                    anchor="center" if compact else "e",
                    justify="center" if compact else "right",
                    wraplength=68 if compact else (
                        140 if width < FORMS_COMPACT_BREAKPOINT else 184
                    ),
                )
        if self.expanded_navigation_group is not None:
            self._toggle_navigation_group(
                self.expanded_navigation_group, force=True
            )

    def _set_workspace_scrollbar(self, first, last):
        self.workspace_scrollbar.set(first, last)
        needs_scroll = scrollbar_needed(first, last)
        is_visible = self.workspace_scrollbar.winfo_manager() == "place"
        if needs_scroll and not is_visible:
            self.workspace_scrollbar.place(
                relx=0, rely=0, relheight=1, width=12
            )
        elif not needs_scroll and is_visible:
            self.workspace_scrollbar.place_forget()
            self.workspace_canvas.yview_moveto(0)

    def _on_workspace_canvas_resize(self, event):
        self.workspace_canvas.itemconfigure(
            self.workspace_window, width=event.width
        )
        self._layout_workspace_text(event.width)
        self._schedule_workspace_sync()

    def _schedule_workspace_sync(self):
        if not hasattr(self, "workspace_canvas"):
            return
        pending = getattr(self, "_workspace_sync_job", None)
        if pending is not None:
            self.root.after_cancel(pending)
        self._workspace_sync_job = self.root.after_idle(
            self._sync_workspace_scrollregion
        )

    def _sync_workspace_scrollregion(self):
        self._workspace_sync_job = None
        self.workspace_pages.update_idletasks()
        viewport_height = self.workspace_canvas.winfo_height()
        active_page = self.active_workspace_tab
        content_height = (
            self._active_page_reqheight(active_page)
            if active_page is not None
            else viewport_height
        )
        content_height = max(viewport_height, content_height)
        self.workspace_canvas.itemconfigure(
            self.workspace_window,
            width=self.workspace_canvas.winfo_width(),
            height=content_height,
        )
        self.workspace_canvas.configure(
            scrollregion=(
                0, 0, self.workspace_canvas.winfo_width(), content_height
            )
        )

    def _active_page_reqheight(self, page):
        active_section = self.active_section_pages.get(page)
        if active_section is None:
            return page.winfo_reqheight()
        return max(page.winfo_reqheight(), active_section.winfo_reqheight())

    def _workspace_tabs(self):
        return (
            self.dashboard_tab,
            self.voucher_tab,
            self.report_tab,
            self.accounts_tab,
            self.calculator_tab,
            self.parties_tab,
            self.inventory_tab,
            self.invoices_tab,
            self.bank_reconciliation_tab,
            self.checks_tab,
            self.online_sources_tab,
        )

    def _on_workspace_mousewheel(self, event):
        widget_path = str(event.widget)
        if not widget_path.startswith(str(self.workspace_pages)):
            return
        if event.widget.winfo_class() == "Treeview":
            if getattr(event, "num", None) == 4:
                event.widget.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                event.widget.yview_scroll(1, "units")
            else:
                units = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
                event.widget.yview_scroll(units, "units")
            return "break"
        if getattr(event, "num", None) == 4:
            units = -1
        elif getattr(event, "num", None) == 5:
            units = 1
        else:
            units = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
        first, last = self.workspace_canvas.yview()
        if last - first >= 1.0:
            return "break"
        self.workspace_canvas.yview_scroll(units, "units")
        return "break"

    def _layout_responsive_forms(self, width):
        narrow = width < NAVIGATION_COMPACT_BREAKPOINT
        compact = width < FORMS_COMPACT_BREAKPOINT
        if hasattr(self, "product_form_fields"):
            self._layout_form_fields(
                self.product_form, self.product_form_fields,
                3 if narrow else 4 if compact else 6, self.product_add_button,
            )
        if hasattr(self, "party_form_fields"):
            self._layout_form_fields(
                self.party_form, self.party_form_fields,
                2 if narrow else 3 if compact else 4, self.party_add_button,
            )
        if hasattr(self, "invoice_form_fields"):
            self._layout_form_fields(
                self.invoice_form, self.invoice_form_fields,
                2 if narrow else 4 if compact else 6, self.invoice_add_button,
            )
        if hasattr(self, "debit_card"):
            if narrow:
                self.debit_card.grid(row=0, column=0, sticky="ew", pady=(0, 6))
                self.credit_card.grid(row=1, column=0, sticky="ew")
                self.voucher_pair_form.columnconfigure(0, weight=1)
                self.voucher_pair_form.columnconfigure(1, weight=0)
            else:
                self.debit_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
                self.credit_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
                self.voucher_pair_form.columnconfigure(0, weight=1)
                self.voucher_pair_form.columnconfigure(1, weight=1)
        if hasattr(self, "tax_settings_field_widgets"):
            self._layout_tax_settings_fields(compact)
        if hasattr(self, "fiscal_period_fields"):
            self._layout_form_fields(
                self.fiscal_period_form,
                self.fiscal_period_fields,
                1 if narrow else 2 if compact else 3,
                self.create_fiscal_period_button,
            )
        if hasattr(self, "bank_setup_fields"):
            self._layout_form_fields(
                self.bank_setup_form,
                self.bank_setup_fields,
                2 if narrow else 4 if compact else 6,
                self.bank_setup_button,
            )
            self._layout_form_fields(
                self.bank_line_form,
                self.bank_line_fields,
                2 if narrow else 4 if compact else 6,
                self.bank_line_add_button,
            )
        if hasattr(self, "invoice_payment_fields"):
            self._layout_form_fields(
                self.invoice_payment_form,
                self.invoice_payment_fields,
                2 if narrow else 3,
                self.invoice_payment_button,
            )
        if hasattr(self, "invoice_return_payment_fields"):
            self._layout_form_fields(
                self.invoice_return_payment_form,
                self.invoice_return_payment_fields,
                2 if narrow else 3,
                self.invoice_return_payment_button,
            )
        if hasattr(self, "account_ledger_fields"):
            self._layout_form_fields(
                self.account_ledger_form,
                self.account_ledger_fields,
                2 if narrow else 3,
                self.account_ledger_button,
            )
        if hasattr(self, "party_ledger_fields"):
            self._layout_form_fields(
                self.party_ledger_form,
                self.party_ledger_fields,
                2 if narrow else 3,
                self.party_ledger_button,
            )
        if hasattr(self, "check_form_fields"):
            self._layout_form_fields(
                self.check_form,
                self.check_form_fields,
                2 if narrow else 4 if compact else 6,
                self.check_register_button,
            )
        if hasattr(self, "invoice_summary_fields"):
            self._layout_invoice_summary(width)
        if hasattr(self, "bank_reconciliation_combo"):
            self._layout_bank_session_bar(width)

    def _layout_form_fields(self, form, fields, columns, button):
        for column in range(12):
            form.columnconfigure(column, weight=0)
        for index, (label, widget) in enumerate(fields):
            row = (index // columns) * 2
            group_column = columns - 1 - index % columns
            label_column = group_column * 2
            label.grid(row=row, column=label_column, padx=4, pady=4, sticky="e")
            widget.grid(
                row=row, column=label_column + 1,
                padx=4, pady=4, sticky="ew",
            )
            form.columnconfigure(label_column, weight=0)
            form.columnconfigure(label_column + 1, weight=1)
        button_row = ((len(fields) + columns - 1) // columns) * 2
        button.grid(
            row=button_row,
            column=0,
            columnspan=columns * 2,
            padx=4,
            pady=8,
            sticky="ew",
        )

    def _layout_invoice_summary(self, width):
        columns = (
            2 if width < NAVIGATION_COMPACT_BREAKPOINT
            else 3 if width < FORMS_COMPACT_BREAKPOINT
            else 4
        )
        for column in range(4):
            self.invoice_summary_frame.columnconfigure(
                column, weight=1 if column < columns else 0
            )
        for index, field in enumerate(self.invoice_summary_fields):
            field.grid(
                row=index // columns,
                column=columns - 1 - index % columns,
                sticky="ew",
                padx=4,
                pady=4,
            )
        footer_row = (len(self.invoice_summary_fields) + columns - 1) // columns
        self.invoice_summary_footer.grid(
            row=footer_row,
            column=0,
            columnspan=columns,
            sticky="ew",
            padx=4,
            pady=(6, 0),
        )

    def _layout_bank_session_bar(self, width):
        compact = width < NAVIGATION_COMPACT_BREAKPOINT
        self.bank_reconciliation_label.grid(
            row=0, column=1, sticky="e", padx=(0, 4), pady=4
        )
        self.bank_reconciliation_combo.grid(
            row=1 if compact else 0,
            column=0,
            columnspan=2 if compact else 1,
            sticky="ew",
            padx=(0, 4),
            pady=4,
        )
        self.bank_reconciliation_combo.configure(
            width=28 if compact else (
                44 if width < FORMS_COMPACT_BREAKPOINT else 62
            )
        )
        self.bank_reconciliation_bar.columnconfigure(0, weight=1)
        self.bank_reconciliation_bar.columnconfigure(1, weight=0)

    def _capture_responsive_wrap_labels(self, parent):
        for widget in parent.winfo_children():
            if isinstance(widget, (tk.Label, ttk.Label)):
                try:
                    wraplength = int(widget.cget("wraplength"))
                except (tk.TclError, ValueError):
                    wraplength = 0
                if wraplength > 0:
                    self.responsive_wrap_labels[widget] = wraplength
            self._capture_responsive_wrap_labels(widget)

    def _layout_workspace_text(self, width):
        wraplength = max(180, width - 24)
        stale_widgets = []
        for widget, preferred_wraplength in self.responsive_wrap_labels.items():
            try:
                if not widget.winfo_exists():
                    stale_widgets.append(widget)
                    continue
                widget.configure(wraplength=min(preferred_wraplength, wraplength))
            except tk.TclError:
                stale_widgets.append(widget)
        for widget in stale_widgets:
            self.responsive_wrap_labels.pop(widget, None)

    def _create_internal_window(
        self, title, preferred_size, minimum_size
    ) -> tk.Toplevel:
        window = tk.Toplevel(self.root)
        window.title(title)
        screen_width = window.winfo_screenwidth()
        screen_height = window.winfo_screenheight()
        width, height, min_width, min_height = fit_window_dimensions(
            screen_width,
            screen_height,
            preferred_size[0],
            preferred_size[1],
            minimum_size[0],
            minimum_size[1],
            margin=64,
        )
        self.root.update_idletasks()
        x = self.root.winfo_rootx() + (
            self.root.winfo_width() - width
        ) // 2
        y = self.root.winfo_rooty() + (
            self.root.winfo_height() - height
        ) // 2
        x = min(max(0, x), max(0, screen_width - width))
        y = min(max(0, y), max(0, screen_height - height))
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.minsize(min_width, min_height)
        window.resizable(True, True)
        window.transient(self.root)
        return window

    def _register_responsive_buttons(
        self, frame, buttons, wide_columns=None, compact_columns=None
    ):
        button_list = tuple(buttons)
        if not button_list:
            return
        group = {
            "frame": frame,
            "buttons": button_list,
            "owner": frame.winfo_toplevel(),
            "wide_columns": wide_columns or len(button_list),
            "compact_columns": compact_columns,
            "columns": None,
        }
        self.responsive_button_groups.append(group)
        frame.bind(
            "<Configure>",
            lambda _event, button_group=group:
                self._layout_responsive_button_group(button_group),
            add="+",
        )
        self._layout_responsive_button_group(group)

    def _remove_responsive_button_groups(self, owner):
        self.responsive_button_groups = [
            group
            for group in self.responsive_button_groups
            if group["owner"] is not owner
        ]

    def _layout_responsive_buttons(self, width):
        live_groups = []
        for group in self.responsive_button_groups:
            frame = group["frame"]
            try:
                if not frame.winfo_exists():
                    continue
            except tk.TclError:
                continue
            live_groups.append(group)
            self._layout_responsive_button_group(group)
        self.responsive_button_groups = live_groups

    def _layout_responsive_button_group(self, group):
        frame = group["frame"]
        if not frame.winfo_exists():
            return
        owner_width = group["owner"].winfo_width()
        available_width = frame.winfo_width()
        if available_width <= 1:
            available_width = owner_width
        minimum_button_width = max(
            (button.winfo_reqwidth() + 8 for button in group["buttons"]),
            default=1,
        )
        columns = responsive_button_columns(
            owner_width,
            available_width,
            minimum_button_width,
            len(group["buttons"]),
            group["wide_columns"],
            group["compact_columns"],
        )
        if group["columns"] == columns:
            return
        group["columns"] = columns
        for column in range(max(group["wide_columns"], 2)):
            frame.columnconfigure(
                column, weight=1 if column < columns else 0
            )
        for index, button in enumerate(group["buttons"]):
            button.grid_forget()
            button.grid(
                row=index // columns,
                column=columns - 1 - (index % columns),
                padx=4,
                pady=4,
                sticky="ew",
            )

    def _layout_inventory_controls(self, width):
        compact = width < FORMS_COMPACT_BREAKPOINT
        if hasattr(self, "inventory_method_label"):
            method_frame = self.inventory_method_frame
            for column in range(3):
                method_frame.columnconfigure(column, weight=0)
            if compact:
                self.inventory_method_label.grid(
                    row=0, column=0, columnspan=2, sticky="e", padx=4, pady=4
                )
                self.inventory_method_combo.grid(
                    row=1, column=0, columnspan=2, sticky="ew", padx=4, pady=4
                )
                self.inventory_method_button.grid(
                    row=2, column=0, columnspan=2, sticky="ew", padx=4, pady=4
                )
                method_frame.columnconfigure(0, weight=1)
                method_frame.columnconfigure(1, weight=1)
            else:
                self.inventory_method_label.grid(
                    row=0, column=2, sticky="e", padx=4, pady=4
                )
                self.inventory_method_combo.grid(
                    row=0, column=1, sticky="ew", padx=4, pady=4
                )
                self.inventory_method_button.grid(
                    row=0, column=0, sticky="ew", padx=4, pady=4
                )
                method_frame.columnconfigure(1, weight=1)
        if hasattr(self, "stock_adjustment_title"):
            adjustment = self.stock_adjustment_frame
            columns = (
                1 if width < NAVIGATION_COMPACT_BREAKPOINT
                else 2 if width < FORMS_COMPACT_BREAKPOINT
                else 3
            )
            for column in range(6):
                adjustment.columnconfigure(column, weight=0)
            self.stock_adjustment_title.grid(
                row=0, column=0, columnspan=columns, sticky="e", padx=4, pady=4
            )
            fields = (
                (self.adjust_product_label, self.adjust_product_combo),
                (self.adjust_quantity_label, self.adjust_quantity_entry),
                (self.adjust_date_label, self.adjust_date_entry),
            )
            for index, (label, widget) in enumerate(fields):
                row = 1 + (index // columns) * 2
                column = columns - 1 - index % columns
                label.grid(row=row, column=column, sticky="e", padx=4, pady=4)
                widget.grid(
                    row=row + 1,
                    column=column,
                    sticky="ew",
                    padx=4,
                    pady=(0, 4),
                )
                adjustment.columnconfigure(column, weight=1)
            button_row = 1 + ((len(fields) + columns - 1) // columns) * 2
            self.stock_adjustment_button.grid(
                row=button_row,
                column=0,
                columnspan=columns,
                sticky="ew",
                padx=4,
                pady=4,
            )

    def _build_section_switcher(self, parent, sections):
        wrapper = ttk.Frame(parent)
        wrapper.pack(fill="both", expand=True)
        toolbar = ttk.Frame(wrapper)
        toolbar.pack(fill="x", pady=(0, 10))
        content = ttk.Frame(wrapper)
        content.pack(fill="both", expand=True)
        pages = {}
        buttons = {}

        def select(key):
            pages[key].tkraise()
            self.active_section_pages[parent] = pages[key]
            self._schedule_workspace_sync()
            for button_key, button in buttons.items():
                selected = button_key == key
                button.configure(
                    bg=(
                        UI_COLORS["accent"]
                        if selected else UI_COLORS["surface_alt"]
                    ),
                    fg="white" if selected else UI_COLORS["text"],
                    font=("Tahoma", 9, "bold" if selected else "normal"),
                )

        for key, title in sections:
            page = ttk.Frame(content, padding=8)
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            pages[key] = page
            button = tk.Button(
                toolbar,
                text=title,
                bg=UI_COLORS["surface_alt"],
                fg=UI_COLORS["text"],
                activebackground=UI_COLORS["accent"],
                activeforeground="white",
                relief="flat",
                bd=0,
                padx=14,
                pady=8,
                cursor="hand2",
                font=("Tahoma", 9),
                command=lambda section=key: select(section),
            )
            buttons[key] = button
        self._register_responsive_buttons(toolbar, buttons.values(), len(sections))
        if sections:
            select(sections[0][0])
        return pages

    def backup_database(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="ذخیرهٔ نسخهٔ پشتیبان",
            defaultextension=".sqlite3",
            filetypes=(("پایگاه دادهٔ حسابینو", "*.sqlite3"), ("همهٔ فایل‌ها", "*.*")),
            confirmoverwrite=True,
        )
        if not destination:
            return
        try:
            self.book.backup_to(destination)
        except (AccountingError, OSError) as error:
            messagebox.showerror("پشتیبان‌گیری", str(error), parent=self.root)
            return
        messagebox.showinfo(
            "پشتیبان‌گیری",
            "نسخهٔ پشتیبان با موفقیت ذخیره شد.",
            parent=self.root,
        )

    def _build_dashboard(self):
        tab = self.dashboard_tab
        ttk.Label(tab, text="نمای کلی", style="Title.TLabel").pack(
            anchor="e", pady=(0, 5)
        )
        intro = ttk.Frame(tab)
        intro.pack(fill="x", pady=(0, 14))
        self.dashboard_subtitle = ttk.Label(
            intro,
            text="وضعیت مالی و کارهایی که امروز نیاز به رسیدگی دارند",
            style="Muted.TLabel",
        )
        self.dashboard_subtitle.pack(side="right", anchor="e")
        today = date.today()
        jalali_year, jalali_month, jalali_day, calendar_cells = (
            jalali_month_calendar(today)
        )
        self.dashboard_period_label = ttk.Label(
            intro,
            text=(
                f"امروز  ·  {persian_digits(jalali_day)} "
                f"{JALALI_MONTH_NAMES[jalali_month - 1]} "
                f"{persian_digits(jalali_year)}"
            ),
            style="Positive.TLabel",
        )
        self.dashboard_period_label.pack(side="left", anchor="w")

        self.dashboard_cards = {}
        self.dashboard_metric_cells = []
        card_frame = ttk.Frame(tab, style="CalendarBand.TFrame", padding=4)
        self.dashboard_metric_frame = card_frame
        card_frame.pack(fill="x")
        metrics = (
            ("assets", "دارایی‌ها"),
            ("liabilities", "بدهی‌ها"),
            ("revenue", "درآمد"),
            ("net_income", "سود / زیان"),
        )
        for index, (key, title) in enumerate(metrics):
            cell = ttk.Frame(
                card_frame, style="MetricCell.TFrame", padding=(18, 14)
            )
            self.dashboard_metric_cells.append(cell)
            ttk.Label(
                cell, text=title, style="CardMuted.TLabel"
            ).pack(anchor="e")
            value = ttk.Label(cell, text="۰ ریال", style="MetricValue.TLabel")
            value.pack(anchor="e", pady=(10, 0))
            self.dashboard_cards[key] = value
        self.dashboard_vertical_separators = [
            ttk.Separator(card_frame, orient="vertical")
            for _ in range(3)
        ]
        self.dashboard_horizontal_separator = ttk.Separator(
            card_frame, orient="horizontal"
        )

        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=(18, 0))
        ttk.Label(
            actions,
            text="کارهای روزانه",
            style="SubTitle.TLabel",
        ).pack(side="right", anchor="e", padx=(0, 14))
        quick_actions = ttk.Frame(actions, style="CardContent.TFrame")
        quick_actions.pack(side="right", fill="x", expand=True)
        shortcuts = (
            (self.voucher_tab, "ثبت سند روزنامه"),
            (self.invoices_tab, "فاکتور خرید و فروش"),
            (self.checks_tab, "پیگیری تسویه و چک‌ها"),
        )
        shortcut_buttons = [
            ttk.Button(
                quick_actions,
                text=title,
                style="Primary.TButton" if index == 0 else "TButton",
                command=lambda target=target: self._select_workspace(target),
            )
            for index, (target, title) in enumerate(shortcuts)
        ]
        self._register_responsive_buttons(
            quick_actions, shortcut_buttons, compact_columns=2
        )

        self.dashboard_work_area = ttk.Frame(tab)
        self.dashboard_work_area.pack(fill="both", expand=True, pady=(18, 0))
        self.dashboard_work_area.rowconfigure(0, weight=1)
        self.dashboard_work_area.columnconfigure(0, weight=3, minsize=440)
        self.dashboard_work_area.columnconfigure(1, weight=2, minsize=280)

        calendar_panel = ttk.Frame(
            self.dashboard_work_area, style="Card.TFrame", padding=16
        )
        self.dashboard_calendar_panel = calendar_panel
        ttk.Label(
            calendar_panel,
            text=(
                f"{JALALI_MONTH_NAMES[jalali_month - 1]} "
                f"{persian_digits(jalali_year)}"
            ),
            style="SubTitle.TLabel",
        ).pack(anchor="e", pady=(0, 12))
        calendar_grid = ttk.Frame(calendar_panel)
        calendar_grid.pack(fill="x")
        for column, weekday in enumerate(JALALI_WEEKDAYS):
            calendar_grid.columnconfigure(column, weight=1)
            ttk.Label(
                calendar_grid,
                text=weekday,
                style="CalendarWeekday.TLabel",
                anchor="center",
                padding=(2, 6),
            ).grid(row=0, column=6 - column, sticky="nsew", padx=1, pady=1)
        for index, day_number in enumerate(calendar_cells):
            if day_number is None:
                day_text = ""
                day_style = "CalendarEmpty.TLabel"
            else:
                day_text = persian_digits(day_number)
                day_style = (
                    "CalendarToday.TLabel"
                    if day_number == jalali_day
                    else "CalendarDay.TLabel"
                )
            ttk.Label(
                calendar_grid,
                text=day_text,
                style=day_style,
                anchor="center",
                padding=(2, 6),
            ).grid(
                row=1 + index // 7,
                column=6 - index % 7,
                sticky="nsew",
                padx=1,
                pady=1,
            )
        ttk.Label(
            calendar_panel,
            text="امروز با رنگ فیروزه‌ای مشخص شده است.",
            style="CardMuted.TLabel",
        ).pack(anchor="e", pady=(12, 0))

        activity_panel = ttk.Frame(
            self.dashboard_work_area, style="Card.TFrame", padding=16
        )
        self.dashboard_activity_panel = activity_panel
        ttk.Label(
            activity_panel,
            text="فعالیت‌های ثبت‌شده",
            style="SubTitle.TLabel",
        ).pack(anchor="e", pady=(0, 12))
        self.dashboard_activity_tree = ttk.Treeview(
            activity_panel,
            columns=("amount", "date", "description"),
            show="headings",
            height=8,
            selectmode="browse",
        )
        for column, title, width in (
            ("amount", "مبلغ", 135),
            ("date", "تاریخ شمسی", 120),
            ("description", "شرح", 240),
        ):
            self.dashboard_activity_tree.heading(column, text=title, anchor="e")
            self.dashboard_activity_tree.column(
                column, width=width, anchor="e", stretch=column == "description"
            )
        self.dashboard_activity_empty = ttk.Label(
            activity_panel,
            text=(
                "هنوز سندی برای این دوره ثبت نشده است.\n"
                "با ثبت اولین عملیات، گردش واقعی آن در این بخش دیده می‌شود."
            ),
            style="CardMuted.TLabel",
            justify="right",
            padding=(8, 24),
        )
        self.dashboard_activity_empty.pack(fill="both", expand=True)

        self.dashboard_workflow_note = ttk.Label(
            tab,
            text=(
                "روال پیشنهادی: رویدادهای مالی را با سند متوازن ثبت کنید؛ فاکتورهای خرید و "
                "فروش را نهایی و سپس مانده‌ها را از دفتر کل و گزارش‌های مالی کنترل کنید."
            ),
            style="Muted.TLabel",
            justify="right",
            wraplength=900,
        )
        self.dashboard_workflow_note.pack(anchor="e", pady=(12, 0))
        self.dashboard_footer_note = ttk.Label(
            tab,
            text="اطلاعات روی همین دستگاه نگهداری می‌شود؛ نسخهٔ پشتیبان را به‌صورت منظم تهیه کنید.",
            style="Muted.TLabel",
        )
        self.dashboard_footer_note.pack(anchor="e", pady=(7, 0))
        self._layout_dashboard_metrics(self.root.winfo_width())

    def _layout_dashboard_metrics(self, width):
        if not hasattr(self, "dashboard_metric_cells"):
            return
        compact = width < DASHBOARD_COMPACT_BREAKPOINT
        for column in range(7):
            self.dashboard_metric_frame.columnconfigure(
                column, weight=1 if column % 2 == 0 else 0
            )
        for cell in self.dashboard_metric_cells:
            cell.grid_remove()
        for separator in self.dashboard_vertical_separators:
            separator.grid_remove()
        self.dashboard_horizontal_separator.grid_remove()

        if compact:
            self.dashboard_work_area.columnconfigure(0, weight=1, minsize=0)
            self.dashboard_work_area.columnconfigure(1, weight=0, minsize=0)
            for index, cell in enumerate(self.dashboard_metric_cells):
                cell.grid(
                    row=2 * (index // 2),
                    column=2 - 2 * (index % 2),
                    columnspan=1,
                    sticky="nsew",
                )
            self.dashboard_vertical_separators[0].grid(
                row=0, column=1, sticky="ns", pady=6
            )
            self.dashboard_vertical_separators[1].grid(
                row=2, column=1, sticky="ns", pady=6
            )
            self.dashboard_horizontal_separator.grid(
                row=1, column=0, columnspan=3, sticky="ew"
            )
            self.dashboard_work_area.rowconfigure(0, weight=3)
            self.dashboard_work_area.rowconfigure(1, weight=2)
            self.dashboard_activity_panel.grid(
                row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 10)
            )
            self.dashboard_calendar_panel.grid(
                row=1, column=0, columnspan=2, sticky="nsew"
            )
        else:
            for index, cell in enumerate(self.dashboard_metric_cells):
                cell.grid(
                    row=0, column=6 - 2 * index, sticky="nsew"
                )
            for index, separator in enumerate(
                self.dashboard_vertical_separators
            ):
                separator.grid(
                    row=0, column=5 - 2 * index, sticky="ns", pady=6
                )
            self.dashboard_work_area.columnconfigure(0, weight=3, minsize=440)
            self.dashboard_work_area.columnconfigure(1, weight=2, minsize=280)
            self.dashboard_work_area.rowconfigure(0, weight=1)
            self.dashboard_calendar_panel.grid(
                row=0, column=1, columnspan=1, sticky="nsew",
                padx=(8, 0), pady=0,
            )
            self.dashboard_activity_panel.grid(
                row=0, column=0, columnspan=1, sticky="nsew",
                padx=(0, 8), pady=0,
            )

    def _build_vouchers(self):
        tab = self.voucher_tab
        ttk.Label(tab, text="ثبت سند حسابداری", style="Title.TLabel").pack(anchor="e")
        form = ttk.Frame(tab, style="Card.TFrame", padding=14)
        form.pack(fill="x", pady=12)
        header = ttk.Frame(form, style="CardContent.TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="تاریخ شمسی (سال/ماه/روز)", style="Card.TLabel").pack(side="right")
        self.date_var = tk.StringVar(value="1405/01/01")
        ttk.Entry(header, textvariable=self.date_var, width=18, justify="right").pack(
            side="right", padx=(8, 20)
        )
        ttk.Label(header, text="شرح سند", style="Card.TLabel").pack(side="right")
        self.description_var = tk.StringVar()
        ttk.Entry(header, textvariable=self.description_var, justify="right").pack(
            side="right", fill="x", expand=True, padx=8
        )

        pair_form = ttk.Frame(form)
        pair_form.pack(fill="x", pady=(14, 10))
        self.voucher_pair_form = pair_form
        debit_card = ttk.Frame(pair_form, style="Card.TFrame", padding=12)
        self.debit_card = debit_card
        debit_card.grid(row=0, column=1, padx=(6, 0), sticky="nsew")
        credit_card = ttk.Frame(pair_form, style="Card.TFrame", padding=12)
        self.credit_card = credit_card
        credit_card.grid(row=0, column=0, padx=(0, 6), sticky="nsew")
        pair_form.columnconfigure(0, weight=1)
        pair_form.columnconfigure(1, weight=1)

        ttk.Label(debit_card, text="۱. حساب بدهکار", style="SubTitle.TLabel").pack(anchor="e")
        self.debit_account_var = tk.StringVar()
        self.debit_account_combo = ttk.Combobox(
            debit_card, textvariable=self.debit_account_var, state="readonly",
            justify="right", width=24,
        )
        self.debit_account_combo.pack(fill="x", pady=(8, 10))
        ttk.Label(debit_card, text="مبلغ بدهکار (ریال)", style="Card.TLabel").pack(anchor="e")
        self.debit_var = tk.StringVar()
        self._amount_entry(debit_card, textvariable=self.debit_var, justify="right").pack(
            fill="x", pady=(4, 0)
        )
        ttk.Label(debit_card, text="طرف حساب (اختیاری)", style="Card.TLabel").pack(anchor="e", pady=(8, 0))
        self.debit_party_var = tk.StringVar()
        self.debit_party_combo = ttk.Combobox(
            debit_card, textvariable=self.debit_party_var, state="readonly",
            justify="right",
        )
        self.debit_party_combo.pack(fill="x", pady=(4, 0))

        ttk.Label(credit_card, text="۲. حساب بستانکار", style="SubTitle.TLabel").pack(anchor="e")
        self.credit_account_var = tk.StringVar()
        self.credit_account_combo = ttk.Combobox(
            credit_card, textvariable=self.credit_account_var, state="readonly",
            justify="right", width=24,
        )
        self.credit_account_combo.pack(fill="x", pady=(8, 10))
        ttk.Label(credit_card, text="مبلغ بستانکار (ریال)", style="Card.TLabel").pack(anchor="e")
        self.credit_var = tk.StringVar()
        self._amount_entry(credit_card, textvariable=self.credit_var, justify="right").pack(
            fill="x", pady=(4, 0)
        )
        ttk.Label(credit_card, text="طرف حساب (اختیاری)", style="Card.TLabel").pack(anchor="e", pady=(8, 0))
        self.credit_party_var = tk.StringVar()
        self.credit_party_combo = ttk.Combobox(
            credit_card, textvariable=self.credit_party_var, state="readonly",
            justify="right",
        )
        self.credit_party_combo.pack(fill="x", pady=(4, 0))

        pair_actions = ttk.Frame(form, style="CardContent.TFrame")
        pair_actions.pack(fill="x", pady=(0, 8))
        pair_action_buttons = ttk.Frame(pair_actions, style="CardContent.TFrame")
        pair_action_buttons.pack(fill="x")
        add_voucher_line_button = ttk.Button(
            pair_action_buttons,
            text="افزودن جفت بدهکار / بستانکار",
            command=self.add_voucher_line,
        )
        self._register_responsive_buttons(
            pair_action_buttons, [add_voucher_line_button]
        )
        self.pair_status_label = ttk.Label(
            pair_actions, text="مبالغ بدهکار و بستانکار باید برابر باشند.",
            style="Card.TLabel",
        )
        self.pair_status_label.pack(anchor="e", padx=4, pady=(0, 5))

        self.lines_tree = self._make_tree(
            form,
            (("account", "حساب", 220), ("party", "طرف حساب", 180),
             ("debit", "بدهکار", 150), ("credit", "بستانکار", 150)),
            height=4,
        )
        actions = ttk.Frame(form, style="CardContent.TFrame")
        actions.pack(fill="x", pady=(8, 0))
        self.voucher_total_label = ttk.Label(actions, text="جمع بدهکار: ۰ | جمع بستانکار: ۰", style="Card.TLabel")
        self.voucher_total_label.pack(anchor="e", padx=4, pady=(0, 5))
        voucher_action_buttons = ttk.Frame(actions, style="CardContent.TFrame")
        voucher_action_buttons.pack(fill="x")
        remove_voucher_line_button = ttk.Button(
            voucher_action_buttons,
            text="حذف سطر انتخاب‌شده",
            command=self.remove_voucher_line,
        )
        save_voucher_button = ttk.Button(
            voucher_action_buttons,
            text="ثبت سند",
            style="Primary.TButton",
            command=self.save_voucher,
        )
        self._register_responsive_buttons(
            voucher_action_buttons,
            [remove_voucher_line_button, save_voucher_button],
        )

        ttk.Label(tab, text="اسناد ثبت‌شده", style="SubTitle.TLabel").pack(anchor="e", pady=(8, 4))
        voucher_list = ttk.Frame(tab)
        voucher_list.pack(fill="both", expand=True)
        self.vouchers_tree = self._make_tree(
            voucher_list,
            (("id", "شماره", 80), ("date", "تاریخ", 150), ("description", "شرح", 500), ("total", "مبلغ", 180)),
            height=7,
        )
        voucher_actions = ttk.Frame(voucher_list)
        voucher_actions.pack(fill="x", pady=(6, 0))
        delete_voucher_button = ttk.Button(
            voucher_actions,
            text="حذف سند انتخاب‌شده",
            command=self.delete_selected_voucher,
        )
        self._register_responsive_buttons(voucher_actions, [delete_voucher_button])

    def _build_reports(self):
        tab = self.report_tab
        ttk.Label(tab, text="گزارش‌های مالی", style="Title.TLabel").pack(anchor="e")
        self.report_pages = self._build_section_switcher(
            tab,
            (
                ("trial", "تراز آزمایشی"),
                ("statements", "صورت‌های مالی"),
                ("ledger", "دفتر کل"),
                ("party_ledger", "گردش طرف حساب"),
                ("fiscal", "سال مالی"),
            ),
        )
        trial_tab = self.report_pages["trial"]
        statements_tab = self.report_pages["statements"]
        ledger_tab = self.report_pages["ledger"]
        party_ledger_tab = self.report_pages["party_ledger"]
        fiscal_tab = self.report_pages["fiscal"]
        self.trial_tree = self._make_tree(
            trial_tab,
            (
                ("code", "کد", 90),
                ("name", "نام حساب", 320),
                ("debit", "مانده بدهکار", 190),
                ("credit", "مانده بستانکار", 190),
            ),
        )
        self.statement_values = {}
        for key, label in (
            ("revenue", "درآمد"),
            ("expenses", "هزینه‌ها"),
            ("net_income", "سود (زیان) خالص"),
            ("assets", "جمع دارایی‌ها"),
            ("liabilities", "جمع بدهی‌ها"),
            ("equity", "حقوق مالکانه با احتساب سود دوره"),
        ):
            row = ttk.Frame(statements_tab, style="Card.TFrame", padding=12)
            row.pack(fill="x", pady=4)
            ttk.Label(row, text=label, style="Card.TLabel").pack(side="right")
            value = ttk.Label(row, text="۰ ریال", style="Card.TLabel")
            value.pack(side="left")
            self.statement_values[key] = value
        self.account_ledger_form = ttk.Frame(
            ledger_tab, style="Card.TFrame", padding=12
        )
        self.account_ledger_form.pack(fill="x", pady=(0, 8))
        self.account_ledger_fields = []
        self.account_ledger_var = tk.StringVar()
        self.account_ledger_start_var = tk.StringVar(value="1405/01/01")
        self.account_ledger_end_var = tk.StringVar(value="1405/12/29")
        ledger_controls = (
            ("سرفصل", self.account_ledger_var, "account"),
            ("از تاریخ", self.account_ledger_start_var, "date"),
            ("تا تاریخ", self.account_ledger_end_var, "date"),
        )
        for label, variable, control_type in ledger_controls:
            label_widget = ttk.Label(
                self.account_ledger_form, text=label, style="Card.TLabel"
            )
            if control_type == "account":
                widget = ttk.Combobox(
                    self.account_ledger_form,
                    textvariable=variable,
                    state="readonly",
                    justify="right",
                    width=28,
                )
                self.account_ledger_combo = widget
            else:
                widget = ttk.Entry(
                    self.account_ledger_form,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            self.account_ledger_fields.append((label_widget, widget))
        self.account_ledger_button = ttk.Button(
            self.account_ledger_form,
            text="نمایش دفتر کل",
            style="Primary.TButton",
            command=self.show_account_ledger,
        )
        self._layout_form_fields(
            self.account_ledger_form,
            self.account_ledger_fields,
            3,
            self.account_ledger_button,
        )
        self.account_ledger_summary = ttk.Label(
            ledger_tab,
            text="برای نمایش گردش، سرفصل و بازهٔ شمسی را انتخاب کنید.",
            style="Muted.TLabel",
            justify="right",
        )
        self.account_ledger_summary.pack(fill="x", anchor="e", pady=(0, 6))
        self.account_ledger_tree = self._make_tree(
            ledger_tab,
            (
                ("date", "تاریخ", 110),
                ("voucher", "شماره سند", 90),
                ("description", "شرح", 250),
                ("party", "طرف حساب", 180),
                ("debit", "بدهکار", 140),
                ("credit", "بستانکار", 140),
                ("balance", "مانده", 150),
            ),
            height=12,
        )

        self.party_ledger_form = ttk.Frame(
            party_ledger_tab, style="Card.TFrame", padding=12
        )
        self.party_ledger_form.pack(fill="x", pady=(0, 8))
        self.party_ledger_fields = []
        self.party_ledger_var = tk.StringVar()
        self.party_ledger_start_var = tk.StringVar(value="1405/01/01")
        self.party_ledger_end_var = tk.StringVar(value="1405/12/29")
        party_ledger_controls = (
            ("طرف حساب", self.party_ledger_var, "party"),
            ("از تاریخ", self.party_ledger_start_var, "date"),
            ("تا تاریخ", self.party_ledger_end_var, "date"),
        )
        for label, variable, control_type in party_ledger_controls:
            label_widget = ttk.Label(
                self.party_ledger_form, text=label, style="Card.TLabel"
            )
            if control_type == "party":
                widget = ttk.Combobox(
                    self.party_ledger_form,
                    textvariable=variable,
                    state="readonly",
                    justify="right",
                    width=28,
                )
                self.party_ledger_combo = widget
            else:
                widget = ttk.Entry(
                    self.party_ledger_form,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            self.party_ledger_fields.append((label_widget, widget))
        self.party_ledger_button = ttk.Button(
            self.party_ledger_form,
            text="نمایش گردش طرف حساب",
            style="Primary.TButton",
            command=self.show_party_ledger,
        )
        self._layout_form_fields(
            self.party_ledger_form,
            self.party_ledger_fields,
            3,
            self.party_ledger_button,
        )
        self.party_ledger_summary = ttk.Label(
            party_ledger_tab,
            text="برای نمایش مانده و گردش، طرف حساب و بازهٔ شمسی را انتخاب کنید.",
            style="Muted.TLabel",
            justify="right",
        )
        self.party_ledger_summary.pack(fill="x", anchor="e", pady=(0, 6))
        self.party_ledger_tree = self._make_tree(
            party_ledger_tab,
            (
                ("date", "تاریخ", 110),
                ("voucher", "شماره سند", 90),
                ("description", "شرح", 280),
                ("debit", "بدهکار", 150),
                ("credit", "بستانکار", 150),
                ("balance", "مانده", 160),
            ),
            height=12,
        )
        ttk.Label(
            fiscal_tab,
            text="مدیریت دوره‌های مالی",
            style="SubTitle.TLabel",
        ).pack(anchor="e", pady=(0, 4))
        ttk.Label(
            fiscal_tab,
            text=(
                "پس از بستن، ثبت و حذف عملیات در بازهٔ سال قفل می‌شود. ماندهٔ آغازین هر گزارش "
                "از گردش واقعی دفتر تا پیش از شروع بازه به دست می‌آید؛ سند افتتاحیهٔ تکراری ساخته نمی‌شود."
            ),
            wraplength=680,
            justify="right",
        ).pack(fill="x", anchor="e", pady=(0, 10))
        self.fiscal_period_form = ttk.Frame(
            fiscal_tab, style="Card.TFrame", padding=12
        )
        self.fiscal_period_form.pack(fill="x", pady=(0, 8))
        self.fiscal_period_fields = []
        self.fiscal_period_name_var = tk.StringVar()
        self.fiscal_period_start_var = tk.StringVar(value="1405/01/01")
        self.fiscal_period_end_var = tk.StringVar(value="1405/12/29")
        for label, variable in (
            ("نام سال مالی", self.fiscal_period_name_var),
            ("از تاریخ", self.fiscal_period_start_var),
            ("تا تاریخ", self.fiscal_period_end_var),
        ):
            label_widget = ttk.Label(
                self.fiscal_period_form, text=label, style="Card.TLabel"
            )
            widget = ttk.Entry(
                self.fiscal_period_form,
                textvariable=variable,
                justify="right",
                width=18,
            )
            self.fiscal_period_fields.append((label_widget, widget))
        self.create_fiscal_period_button = ttk.Button(
            self.fiscal_period_form,
            text="افزودن دوره",
            command=self.create_fiscal_period,
        )
        self._layout_form_fields(
            self.fiscal_period_form,
            self.fiscal_period_fields,
            3,
            self.create_fiscal_period_button,
        )
        self.fiscal_period_tree = self._make_tree(
            fiscal_tab,
            (
                ("id", "شناسه", 80),
                ("name", "نام", 140),
                ("start", "شروع", 140),
                ("end", "پایان", 140),
                ("status", "وضعیت", 110),
                ("voucher", "سند بستن", 110),
            ),
            height=9,
        )
        fiscal_actions = ttk.Frame(fiscal_tab, style="CardContent.TFrame")
        fiscal_actions.pack(fill="x", pady=(8, 0))
        close_fiscal_period_button = ttk.Button(
            fiscal_actions,
            text="بستن سال مالی انتخاب‌شده",
            style="Primary.TButton",
            command=self.close_selected_fiscal_period,
        )
        reopen_fiscal_period_button = ttk.Button(
            fiscal_actions,
            text="بازگشایی سال مالی",
            command=self.reopen_selected_fiscal_period,
        )
        self._register_responsive_buttons(
            fiscal_actions,
            [close_fiscal_period_button, reopen_fiscal_period_button],
        )
        ttk.Button(
            tab, text="به‌روزرسانی گزارش‌ها", command=self.refresh_all
        ).pack(fill="x", pady=(8, 0))

    def create_fiscal_period(self):
        try:
            self.book.create_fiscal_period(
                self.fiscal_period_name_var.get(),
                self.fiscal_period_start_var.get().strip(),
                self.fiscal_period_end_var.get().strip(),
            )
        except AccountingError as error:
            messagebox.showerror("ثبت سال مالی", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo("ثبت سال مالی", "دورهٔ مالی اضافه شد.", parent=self.root)

    def close_selected_fiscal_period(self):
        selection = self.fiscal_period_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "بستن سال مالی",
                "یک دوره را از فهرست انتخاب کنید.",
                parent=self.root,
            )
            return
        period_id = int(selection[0])
        period = next(
            item for item in self.book.fiscal_periods()
            if item["id"] == period_id
        )
        if not messagebox.askyesno(
            "تأیید بستن سال مالی",
            f"سال «{period['name']}» بسته شود؟ درآمد و هزینه تا پایان دوره به "
            "سود و زیان انباشته منتقل و ثبت‌های این بازه قفل می‌شوند.",
            parent=self.root,
        ):
            return
        try:
            voucher_id = self.book.close_fiscal_period(period_id)
        except AccountingError as error:
            messagebox.showerror("بستن سال مالی", str(error), parent=self.root)
            return
        self.refresh_all()
        message = (
            f"سال مالی بسته شد. شمارهٔ سند بستن: {voucher_id}."
            if voucher_id is not None
            else "سال مالی بسته شد؛ در این دوره گردش درآمد یا هزینه‌ای برای بستن نبود."
        )
        messagebox.showinfo("بستن سال مالی", message, parent=self.root)

    def reopen_selected_fiscal_period(self):
        selection = self.fiscal_period_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "بازگشایی سال مالی",
                "یک دوره را از فهرست انتخاب کنید.",
                parent=self.root,
            )
            return
        period_id = int(selection[0])
        period = next(
            item for item in self.book.fiscal_periods()
            if item["id"] == period_id
        )
        if not messagebox.askyesno(
            "تأیید بازگشایی سال مالی",
            f"سال «{period['name']}» بازگشایی شود؟ سند بستن آن حذف و امکان ثبت در بازه "
            "دوباره فعال می‌شود.",
            parent=self.root,
        ):
            return
        try:
            self.book.reopen_fiscal_period(period_id)
        except AccountingError as error:
            messagebox.showerror("بازگشایی سال مالی", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo(
            "بازگشایی سال مالی",
            "سال مالی بازگشایی شد؛ اکنون می‌توان اصلاحات لازم را ثبت کرد.",
            parent=self.root,
        )

    def show_account_ledger(self):
        try:
            account_code = self.accounts_by_label[self.account_ledger_var.get()]
            report = self.book.account_ledger(
                account_code,
                self.account_ledger_start_var.get().strip(),
                self.account_ledger_end_var.get().strip(),
            )
        except (KeyError, AccountingError) as error:
            messagebox.showerror("دفتر کل", str(error), parent=self.root)
            return
        self.account_ledger_tree.delete(
            *self.account_ledger_tree.get_children()
        )
        for row in report["entries"]:
            self.account_ledger_tree.insert(
                "",
                "end",
                values=(
                    row["date"],
                    row["voucher_id"],
                    row["description"],
                    row["party_name"] or "—",
                    rial(row["debit"]) if row["debit"] else "—",
                    rial(row["credit"]) if row["credit"] else "—",
                    signed_rial(row["balance"]),
                ),
            )
        side = "بدهکار" if report["normal_side"] == "debit" else "بستانکار"
        self.account_ledger_summary.configure(
            text=(
                f"{report['account_code']} | {report['account_name']} | "
                f"ماندهٔ آغازین ({side} مثبت): {signed_rial(report['opening_balance'])} | "
                f"جمع بدهکار: {rial(report['period_debit'])} | "
                f"جمع بستانکار: {rial(report['period_credit'])} | "
                f"ماندهٔ پایانی: {signed_rial(report['closing_balance'])}"
            )
        )

    def show_party_ledger(self):
        try:
            party_id = self.parties_by_label[self.party_ledger_var.get()]
            report = self.book.party_ledger(
                party_id,
                self.party_ledger_start_var.get().strip(),
                self.party_ledger_end_var.get().strip(),
            )
        except (KeyError, AccountingError) as error:
            messagebox.showerror("گردش طرف حساب", str(error), parent=self.root)
            return
        self.party_ledger_tree.delete(*self.party_ledger_tree.get_children())
        for row in report["entries"]:
            self.party_ledger_tree.insert(
                "",
                "end",
                values=(
                    row["date"],
                    row["voucher_id"],
                    row["description"],
                    rial(row["debit"]) if row["debit"] else "—",
                    rial(row["credit"]) if row["credit"] else "—",
                    signed_rial(row["balance"]),
                ),
            )
        side = "بدهکار" if report["normal_side"] == "debit" else "بستانکار"
        self.party_ledger_summary.configure(
            text=(
                f"{report['party_name']} | حساب {report['account_code']} | "
                f"ماندهٔ آغازین ({side} مثبت): {signed_rial(report['opening_balance'])} | "
                f"جمع بدهکار: {rial(report['period_debit'])} | "
                f"جمع بستانکار: {rial(report['period_credit'])} | "
                f"ماندهٔ پایانی: {signed_rial(report['closing_balance'])}"
            )
        )

    def _build_accounts(self):
        tab = self.accounts_tab
        ttk.Label(tab, text="سرفصل‌های پیش‌فرض", style="Title.TLabel").pack(anchor="e")
        ttk.Label(
            tab,
            text="این فهرست نمونه است و با توجه به نوع فعالیت و نیاز شرکت باید توسط حسابدار تنظیم شود.",
        ).pack(anchor="e", pady=(4, 10))
        self.accounts_tree = self._make_tree(
            tab,
            (("code", "کد", 120), ("name", "نام حساب", 360), ("category", "گروه", 180), ("side", "ماهیت", 150)),
        )

    def _build_parties(self):
        tab = self.parties_tab
        ttk.Label(tab, text="طرف‌های حساب", style="Title.TLabel").pack(anchor="e")
        form = ttk.Frame(tab, style="Card.TFrame", padding=12)
        form.pack(fill="x", pady=10)
        self.party_type_var = tk.StringVar(value="مشتری")
        self.party_name_var = tk.StringVar()
        self.party_code_var = tk.StringVar()
        self.party_phone_var = tk.StringVar()
        self.party_form = form
        self.party_form_fields = []
        fields = (
            ("نوع", self.party_type_var, ("مشتری", "فروشنده")),
            ("نام", self.party_name_var, None),
            ("کد ملی", self.party_code_var, None),
            ("تلفن", self.party_phone_var, None),
        )
        for index, (label, variable, values) in enumerate(fields):
            label_widget = ttk.Label(form, text=label, style="Card.TLabel")
            if values:
                widget = ttk.Combobox(
                    form, textvariable=variable, values=values, state="readonly",
                    justify="right", width=12,
                )
            else:
                widget = ttk.Entry(form, textvariable=variable, justify="right", width=18)
            self.party_form_fields.append((label_widget, widget))
        self.party_add_button = ttk.Button(
            form, text="افزودن طرف حساب", command=self.save_party
        )
        self._layout_form_fields(form, self.party_form_fields, 4, self.party_add_button)
        self.parties_tree = self._make_tree(
            tab,
            (("type", "نوع", 120), ("name", "نام", 300), ("code", "کد ملی", 180), ("phone", "تلفن", 180)),
            height=14,
        )

    def save_party(self):
        try:
            party_type = "customer" if self.party_type_var.get() == "مشتری" else "supplier"
            self.book.add_party(
                party_type,
                self.party_name_var.get(),
                self.party_code_var.get(),
                self.party_phone_var.get(),
            )
        except AccountingError as error:
            messagebox.showerror("ثبت طرف حساب", str(error), parent=self.root)
            return
        self.party_name_var.set("")
        self.party_code_var.set("")
        self.party_phone_var.set("")
        self.refresh_all()

    def _on_product_type_changed(self):
        is_service = self.product_type_var.get() == "خدمت"
        self.product_initial_stock_entry.configure(
            state="disabled" if is_service else "normal"
        )
        if is_service:
            self.product_initial_stock_var.set("0")

    def _build_inventory(self):
        tab = self.inventory_tab
        ttk.Label(tab, text="کالا، خدمات و موجودی", style="Title.TLabel").pack(anchor="e")
        method_frame = ttk.Frame(tab, style="Card.TFrame", padding=10)
        method_frame.pack(fill="x", pady=(8, 4))
        self.inventory_method_frame = method_frame
        self.inventory_method_label = ttk.Label(
            method_frame, text="روش بهایابی موجودی", style="Card.TLabel"
        )
        self.inventory_method_var = tk.StringVar()
        self.inventory_method_labels = {
            "میانگین موزون": "weighted_average",
            "FIFO (اولین وارده، اولین صادره)": "fifo",
            "LIFO (آخرین وارده، اولین صادره)": "lifo",
        }
        self.inventory_method_combo = ttk.Combobox(
            method_frame,
            textvariable=self.inventory_method_var,
            values=list(self.inventory_method_labels),
            state="readonly",
            justify="right",
            width=34,
        )
        self.inventory_method_button = ttk.Button(
            method_frame,
            text="اعمال روش",
            command=self.save_inventory_cost_method,
        )
        ttk.Label(
            tab,
            text="تغییر روش فقط بر فروش‌های بعدی اثر دارد؛ ماندهٔ فعلی به‌عنوان لایهٔ مبنا حفظ می‌شود.",
            style="Muted.TLabel",
        ).pack(anchor="e", pady=(0, 4))
        toolbar = ttk.Frame(tab)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="جست‌وجو در کالاها", style="Muted.TLabel").pack(side="right")
        self.product_search_var = tk.StringVar()
        search = ttk.Entry(toolbar, textvariable=self.product_search_var, width=28, justify="right")
        search.pack(side="right", padx=8)
        self.product_search_var.trace_add("write", lambda *_: self._filter_products())
        form = ttk.Frame(tab, style="Card.TFrame", padding=12)
        form.pack(fill="x", pady=10)
        self.product_code_var = tk.StringVar()
        self.product_name_var = tk.StringVar()
        self.product_type_var = tk.StringVar(value="کالا")
        self.product_unit_var = tk.StringVar(value="عدد")
        self.product_purchase_var = tk.StringVar()
        self.product_sale_var = tk.StringVar()
        self.product_initial_stock_var = tk.StringVar(value="0")
        self.product_form = form
        self.product_form_fields = []
        inputs = (
            ("کد", self.product_code_var, 10),
            ("نام کالا", self.product_name_var, 22),
            ("نوع مورد", self.product_type_var, ("کالا", "خدمت")),
            ("واحد", self.product_unit_var, 8),
            ("قیمت خرید", self.product_purchase_var, 14),
            ("قیمت فروش", self.product_sale_var, 14),
            ("موجودی اولیه", self.product_initial_stock_var, 10),
        )
        for label, variable, width in inputs:
            label_widget = ttk.Label(form, text=label, style="Card.TLabel")
            if label == "نوع مورد":
                widget = ttk.Combobox(
                    form,
                    textvariable=variable,
                    values=width,
                    state="readonly",
                    justify="right",
                    width=12,
                )
                self.product_type_combo = widget
                widget.bind(
                    "<<ComboboxSelected>>",
                    lambda _event: self._on_product_type_changed(),
                )
            else:
                entry_type = self._amount_entry if label in (
                    "قیمت خرید", "قیمت فروش", "موجودی اولیه"
                ) else ttk.Entry
                widget = entry_type(
                    form, textvariable=variable, justify="right", width=width
                )
                if label == "قیمت خرید":
                    self.product_purchase_entry = widget
                elif label == "موجودی اولیه":
                    self.product_initial_stock_entry = widget
            self.product_form_fields.append((label_widget, widget))
        self.product_add_button = ttk.Button(
            form, text="افزودن کالا/خدمت", command=self.save_product
        )
        self._layout_form_fields(form, self.product_form_fields, 6, self.product_add_button)
        self._on_product_type_changed()
        adjustment = ttk.Frame(tab, style="Card.TFrame", padding=10)
        adjustment.pack(fill="x", pady=(0, 8))
        self.stock_adjustment_frame = adjustment
        self.stock_adjustment_title = ttk.Label(
            adjustment, text="تعدیل موجودی", style="Card.TLabel"
        )
        self.adjust_product_var = tk.StringVar()
        self.adjust_quantity_var = tk.StringVar()
        self.adjust_date_var = tk.StringVar(value="1405/01/01")
        self.adjust_product_combo = ttk.Combobox(
            adjustment, textvariable=self.adjust_product_var, state="readonly",
            justify="right", width=24,
        )
        self.adjust_product_label = ttk.Label(
            adjustment, text="کالا", style="Card.TLabel"
        )
        self.adjust_quantity_entry = self._amount_entry(
            adjustment, textvariable=self.adjust_quantity_var,
            justify="right", width=12,
        )
        self.adjust_quantity_label = ttk.Label(
            adjustment, text="موجودی واقعی", style="Card.TLabel"
        )
        self.adjust_date_entry = ttk.Entry(
            adjustment, textvariable=self.adjust_date_var,
            justify="right", width=14,
        )
        self.adjust_date_label = ttk.Label(
            adjustment, text="تاریخ تعدیل", style="Card.TLabel"
        )
        self.stock_adjustment_button = ttk.Button(
            adjustment, text="ثبت تعدیل", command=self.save_stock_adjustment
        )
        self._layout_inventory_controls(self.root.winfo_width())
        self.products_tree = self._make_tree(
            tab,
            (("code", "کد", 100), ("name", "نام کالا/خدمت", 280),
             ("type", "نوع", 90), ("unit", "واحد", 100),
             ("purchase", "قیمت خرید (ریال)", 170), ("sale", "قیمت فروش (ریال)", 170),
             ("stock", "موجودی", 140), ("average_cost", "میانگین بهای واحد", 170),
             ("inventory_value", "ارزش موجودی (ریال)", 190)),
            height=14,
        )

    def save_inventory_cost_method(self):
        selected_method = self.inventory_method_labels.get(
            self.inventory_method_var.get()
        )
        if selected_method is None:
            messagebox.showerror(
               "روش بهایابی", "یک روش معتبر انتخاب کنید.", parent=self.root
            )
            return
        try:
            previous_method = self.book.inventory_cost_method()
            self.book.set_inventory_cost_method(selected_method)
        except AccountingError as error:
            messagebox.showerror("روش بهایابی", str(error), parent=self.root)
            return
        self.refresh_all()
        if selected_method == "lifo":
            messagebox.showwarning(
               "هشدار روش LIFO",
               "LIFO برای مدیریت داخلی قابل انتخاب است؛ پیش از استفاده در گزارش‌های رسمی، "
               "مجازبودن آن را با حسابدار و استانداردهای جاری بررسی کنید.",
               parent=self.root,
            )
        elif previous_method != selected_method:
            messagebox.showinfo(
               "روش بهایابی",
               "روش جدید ذخیره شد. بهای فروش‌های ثبت‌شده تغییر نمی‌کند و روش جدید "
               "از موجودی فعلی به بعد اعمال می‌شود.",
               parent=self.root,
            )

    def save_product(self):
        try:
            purchase = parse_amount(self.product_purchase_var.get() or "0", "قیمت خرید")
            sale = parse_amount(self.product_sale_var.get() or "0", "قیمت فروش")
            initial_stock = parse_amount(self.product_initial_stock_var.get() or "0", "موجودی اولیه")
            item_type = "service" if self.product_type_var.get() == "خدمت" else "goods"
            self.book.add_product(
                self.product_code_var.get(),
                self.product_name_var.get(),
                self.product_unit_var.get(),
                purchase,
                sale,
                initial_stock,
                item_type,
            )
        except (AccountingError, ValueError) as error:
            messagebox.showerror("ثبت کالا/خدمت", str(error), parent=self.root)
            return
        self.product_code_var.set("")
        self.product_name_var.set("")
        self.product_purchase_var.set("")
        self.product_sale_var.set("")
        self.product_initial_stock_var.set("0")
        self.refresh_all()

    def save_stock_adjustment(self):
        try:
            product_id = self.stock_products_by_label[self.adjust_product_var.get()]
            quantity = parse_amount(self.adjust_quantity_var.get(), "موجودی واقعی")
            self.book.adjust_stock(
                product_id, quantity, self.adjust_date_var.get().strip()
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("تعدیل موجودی", str(error), parent=self.root)
            return
        self.adjust_quantity_var.set("")
        self.refresh_all()
        messagebox.showinfo("تعدیل موجودی", "موجودی کالا با موفقیت تعدیل شد.", parent=self.root)

    def _filter_products(self):
        query = self.product_search_var.get().strip()
        self.products_tree.delete(*self.products_tree.get_children())
        for product in self.book.products():
            searchable = f"{product['code']} {product['name']} {product['unit']}"
            if query and query not in searchable:
                continue
            self.products_tree.insert(
                "",
                "end",
                values=(
                    product["code"],
                    product["name"],
                    "خدمت" if product["item_type"] == "service" else "کالا",
                    product["unit"],
                    rial(product["purchase_price"]),
                    rial(product["sale_price"]),
                    f"{product['stock']:,.0f} {product['unit']}",
                    rial(product["average_cost"]),
                    rial(product["inventory_value"]),
                ),
            )

        self.dashboard_activity_tree.delete(
            *self.dashboard_activity_tree.get_children()
        )
        recent_vouchers = sorted(
            vouchers, key=lambda voucher: voucher["id"], reverse=True
        )[:8]
        for voucher in recent_vouchers:
            self.dashboard_activity_tree.insert(
                "",
                "end",
                iid=f"dashboard-{voucher['id']}",
                values=(
                    rial(voucher["total"]),
                    voucher["date"],
                    voucher["description"],
                ),
            )
        if recent_vouchers:
            self.dashboard_activity_empty.pack_forget()
            self.dashboard_activity_tree.pack(fill="both", expand=True)
        else:
            self.dashboard_activity_tree.pack_forget()
            self.dashboard_activity_empty.pack(fill="both", expand=True)

    def _build_invoices(self):
        tab = self.invoices_tab
        ttk.Label(tab, text="فاکتور فروش و خرید کالا/خدمت", style="Title.TLabel").pack(anchor="e")
        form = ttk.Frame(tab, style="Card.TFrame", padding=12)
        form.pack(fill="x", pady=10)
        self.invoice_form = form
        self.invoice_form_fields = []
        self.invoice_type_var = tk.StringVar(value="فروش")
        self.invoice_type_var.trace_add("write", lambda *_: self._on_invoice_type_changed())
        self.invoice_party_var = tk.StringVar()
        self.invoice_date_var = tk.StringVar(value="1405/01/01")
        self.invoice_product_var = tk.StringVar()
        self.invoice_quantity_var = tk.StringVar()
        self.invoice_price_var = tk.StringVar()
        self.invoice_discount_var = tk.StringVar(value="0")
        self.invoice_taxable_var = tk.BooleanVar(value=False)
        self.invoice_settlement_mode_var = tk.StringVar(value="نسیه")
        self.invoice_check_number_var = tk.StringVar()
        self.invoice_check_due_date_var = tk.StringVar(value="1405/01/01")
        self.invoice_check_amount_var = tk.StringVar()
        self.invoice_check_bank_name_var = tk.StringVar()
        self.pending_invoice_lines: list[tuple[int, int, int]] = []
        controls = (
            ("نوع", self.invoice_type_var, ("فروش", "خرید"), "readonly"),
            ("طرف حساب", self.invoice_party_var, [], "readonly"),
            ("تاریخ", self.invoice_date_var, None, "normal"),
            ("کالا/خدمت", self.invoice_product_var, [], "readonly"),
            ("تعداد", self.invoice_quantity_var, None, "normal"),
            ("قیمت واحد", self.invoice_price_var, None, "normal"),
            ("تخفیف کل (ریال)", self.invoice_discount_var, None, "normal"),
        )
        for index, (label, variable, values, state) in enumerate(controls):
            label_widget = ttk.Label(form, text=label, style="Card.TLabel")
            if values is not None:
                widget = ttk.Combobox(
                    form, textvariable=variable, values=values, state=state,
                    justify="right", width=14,
                )
            else:
                widget = self._amount_entry(
                    form, textvariable=variable, justify="right", width=14
                )
            self.invoice_form_fields.append((label_widget, widget))
            if label == "طرف حساب":
                self.invoice_party_combo = widget
            if label == "کالا/خدمت":
                self.invoice_product_combo = widget
                widget.bind("<<ComboboxSelected>>", self._suggest_invoice_price)
        self.invoice_add_button = ttk.Button(
            form, text="افزودن ردیف به فاکتور", command=self.add_invoice_line
        )
        self._layout_form_fields(
            form, self.invoice_form_fields, 6, self.invoice_add_button
        )
        self.invoice_lines_tree = self._make_tree(
            tab,
            (("product", "کالا/خدمت", 300), ("quantity", "تعداد", 110),
             ("unit_price", "قیمت واحد (ریال)", 180), ("total", "جمع ردیف (ریال)", 190)),
            height=5,
        )
        invoice_actions = ttk.Frame(tab, style="Card.TFrame", padding=10)
        invoice_actions.pack(fill="x", pady=(0, 10))
        invoice_summary = ttk.Frame(invoice_actions, style="CardContent.TFrame")
        self.invoice_summary_frame = invoice_summary
        invoice_summary.pack(fill="x", pady=(0, 6))
        self.invoice_summary_fields = []
        for label, variable, control_type in (
            ("نوع تسویه", self.invoice_settlement_mode_var, "settlement"),
            ("شماره چک", self.invoice_check_number_var, "text"),
            ("سررسید چک", self.invoice_check_due_date_var, "text"),
            ("مبلغ چک", self.invoice_check_amount_var, "amount"),
            ("بانک", self.invoice_check_bank_name_var, "text"),
        ):
            field = ttk.Frame(invoice_summary, style="CardContent.TFrame")
            ttk.Label(field, text=label, style="Card.TLabel").pack(
                anchor="e", pady=(0, 3)
            )
            if control_type == "settlement":
                widget = ttk.Combobox(
                    field,
                    textvariable=variable,
                    values=("نسیه", "نقدی", "چکی"),
                    state="readonly",
                    justify="right",
                    width=10,
                )
                self.invoice_settlement_mode_combo = widget
            elif control_type == "amount":
                widget = self._amount_entry(
                    field,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            else:
                widget = ttk.Entry(
                    field,
                    textvariable=variable,
                    justify="right",
                    width=14,
                )
            widget.pack(fill="x")
            self.invoice_summary_fields.append(field)
        self.invoice_summary_footer = ttk.Frame(
            invoice_summary, style="CardContent.TFrame"
        )
        self.invoice_taxable_checkbutton = ttk.Checkbutton(
            self.invoice_summary_footer,
            text="مشمول ارزش افزوده",
            variable=self.invoice_taxable_var,
            command=self._update_invoice_total,
        )
        self.invoice_taxable_checkbutton.pack(side="right", padx=4)
        self.invoice_total_label = ttk.Label(
            self.invoice_summary_footer,
            text="جمع فاکتور: ۰ ریال",
            style="SubTitle.TLabel",
        )
        self.invoice_total_label.pack(side="left", padx=4)
        self._layout_invoice_summary(self.root.winfo_width())
        self.invoice_discount_var.trace_add("write", lambda *_: self._update_invoice_total())
        invoice_action_buttons = ttk.Frame(
            invoice_actions, style="CardContent.TFrame"
        )
        self.invoice_action_buttons = invoice_action_buttons
        invoice_action_buttons.pack(fill="x")
        remove_invoice_line_button = ttk.Button(
            invoice_action_buttons, text="حذف ردیف انتخاب‌شده",
            command=self.remove_invoice_line,
        )
        post_invoice_button = ttk.Button(
            invoice_action_buttons, text="ثبت نهایی و صدور سند",
            style="Primary.TButton", command=self.save_invoice,
        )
        return_invoice_button = ttk.Button(
            invoice_action_buttons, text="ثبت برگشت از فاکتور انتخابی",
            command=self.open_invoice_return_dialog,
        )
        self._register_responsive_buttons(
            invoice_action_buttons,
            [remove_invoice_line_button, post_invoice_button, return_invoice_button],
        )

        payment_form = ttk.Frame(tab, style="Card.TFrame", padding=10)
        payment_form.pack(fill="x", pady=(0, 6))
        ttk.Label(
            payment_form, text="ثبت دریافت/پرداخت برای فاکتور انتخابی",
            style="Card.TLabel",
        ).pack(anchor="e")
        self.invoice_payment_form = ttk.Frame(
            payment_form, style="CardContent.TFrame"
        )
        self.invoice_payment_form.pack(fill="x", pady=(5, 0))
        self.invoice_payment_fields = []
        self.invoice_payment_date_var = tk.StringVar(value="1405/01/01")
        self.invoice_payment_amount_var = tk.StringVar()
        self.invoice_payment_account_var = tk.StringVar()
        payment_control_specs = (
            ("تاریخ", self.invoice_payment_date_var, "date"),
            ("مبلغ (ریال)", self.invoice_payment_amount_var, "amount"),
            ("صندوق/بانک", self.invoice_payment_account_var, "account"),
        )
        for label, variable, control_type in payment_control_specs:
            label_widget = ttk.Label(
                self.invoice_payment_form, text=label, style="Card.TLabel"
            )
            if control_type == "date":
                widget = ttk.Entry(
                    self.invoice_payment_form,
                    textvariable=variable,
                    justify="right",
                    width=14,
                )
            elif control_type == "amount":
                widget = self._amount_entry(
                    self.invoice_payment_form,
                    textvariable=variable,
                    justify="right",
                    width=18,
                )
            else:
                widget = ttk.Combobox(
                    self.invoice_payment_form,
                    textvariable=variable,
                    state="readonly",
                    justify="right",
                    width=22,
                )
                self.invoice_payment_account_combo = widget
            self.invoice_payment_fields.append((label_widget, widget))
        self.invoice_payment_button = ttk.Button(
            self.invoice_payment_form,
            text="ثبت تسویه",
            command=self.record_selected_invoice_payment,
        )
        self._layout_form_fields(
            self.invoice_payment_form,
            self.invoice_payment_fields,
            3,
            self.invoice_payment_button,
        )
        self.invoice_payment_status_label = ttk.Label(
            payment_form,
            text="یک فاکتور نهایی‌شده را از فهرست انتخاب کنید.",
            style="Muted.TLabel",
        )
        self.invoice_payment_status_label.pack(anchor="e", pady=(4, 0))
        ttk.Label(tab, text="فاکتورهای نهایی‌شده").pack(anchor="e", pady=(8, 4))
        self.invoices_tree = self._make_tree(
            tab,
            (("id", "شماره", 80), ("type", "نوع", 100), ("date", "تاریخ", 140),
             ("party", "طرف حساب", 180), ("subtotal", "جمع ردیف‌ها", 150),
             ("discount", "تخفیف", 120), ("vat", "ارزش افزوده", 130),
             ("total", "مبلغ نهایی", 150), ("paid", "پرداخت‌شده", 150),
             ("remaining", "مانده", 150), ("status", "وضعیت", 100)),
            height=12,
        )
        self.invoices_tree.bind(
            "<<TreeviewSelect>>", lambda _event: self._update_invoice_payment_status()
        )
        ttk.Label(tab, text="برگشت‌های ثبت‌شده").pack(anchor="e", pady=(10, 4))
        self.invoice_returns_tree = self._make_tree(
            tab,
            (("id", "شماره برگشت", 100), ("invoice_id", "فاکتور اصلی", 100),
             ("type", "نوع", 80), ("date", "تاریخ", 120),
             ("party", "طرف حساب", 150), ("total", "مبلغ برگشت", 140),
             ("paid", "تسویه‌شده", 130), ("remaining", "مانده", 130),
             ("status", "وضعیت", 90)),
            height=6,
        )
        return_payment_form = ttk.Frame(tab, style="Card.TFrame", padding=10)
        return_payment_form.pack(fill="x", pady=(6, 8))
        ttk.Label(
            return_payment_form,
            text="ثبت جداگانهٔ استرداد وجه/دریافت از فروشنده برای برگشت انتخابی",
            style="Card.TLabel",
        ).pack(anchor="e")
        self.invoice_return_payment_form = ttk.Frame(
            return_payment_form, style="CardContent.TFrame"
        )
        self.invoice_return_payment_form.pack(fill="x", pady=(5, 0))
        self.invoice_return_payment_fields = []
        self.invoice_return_payment_date_var = tk.StringVar(value="1405/01/01")
        self.invoice_return_payment_amount_var = tk.StringVar()
        self.invoice_return_payment_account_var = tk.StringVar()
        for label, variable, control_type in (
            ("تاریخ", self.invoice_return_payment_date_var, "date"),
            ("مبلغ (ریال)", self.invoice_return_payment_amount_var, "amount"),
            ("صندوق/بانک", self.invoice_return_payment_account_var, "account"),
        ):
            label_widget = ttk.Label(
                self.invoice_return_payment_form, text=label, style="Card.TLabel"
            )
            if control_type == "date":
                widget = ttk.Entry(
                    self.invoice_return_payment_form,
                    textvariable=variable, justify="right", width=14,
                )
            elif control_type == "amount":
                widget = self._amount_entry(
                    self.invoice_return_payment_form,
                    textvariable=variable, justify="right", width=18,
                )
            else:
                widget = ttk.Combobox(
                    self.invoice_return_payment_form,
                    textvariable=variable, state="readonly",
                    justify="right", width=22,
                )
                self.invoice_return_payment_account_combo = widget
            self.invoice_return_payment_fields.append((label_widget, widget))
        self.invoice_return_payment_button = ttk.Button(
            self.invoice_return_payment_form,
            text="ثبت استرداد/دریافت",
            command=self.record_selected_invoice_return_payment,
        )
        self._layout_form_fields(
            self.invoice_return_payment_form,
            self.invoice_return_payment_fields,
            3,
            self.invoice_return_payment_button,
        )
        self.invoice_return_payment_status_label = ttk.Label(
            return_payment_form,
            text="یک برگشت نهایی‌شده را از فهرست انتخاب کنید.",
            style="Muted.TLabel",
        )
        self.invoice_return_payment_status_label.pack(anchor="e", pady=(4, 0))
        self.invoice_returns_tree.bind(
            "<<TreeviewSelect>>",
            lambda _event: self._update_invoice_return_payment_status(),
        )

    def open_invoice_return_dialog(self):
        selection = self.invoices_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "ثبت برگشت", "یک فاکتور نهایی‌شده را انتخاب کنید.", parent=self.root
            )
            return
        invoice_id = int(selection[0])
        invoice = next(
            (row for row in self.book.invoices() if row["id"] == invoice_id),
            None,
        )
        if invoice is None or invoice["status"] != "posted":
            messagebox.showerror(
                "ثبت برگشت", "برگشت فقط برای فاکتور نهایی‌شده امکان‌پذیر است.",
                parent=self.root,
            )
            return
        lines = self.book.invoice_lines(invoice_id)
        available_lines = [
            line for line in lines
            if line["quantity"] > line["returned_quantity"]
        ]
        if not available_lines:
            messagebox.showinfo(
                "ثبت برگشت", "تمام تعدادهای این فاکتور قبلاً برگشت شده‌اند.",
                parent=self.root,
            )
            return

        dialog = self._create_internal_window(
            f"برگشت از فاکتور شمارهٔ {invoice_id}",
            preferred_size=(900, 620),
            minimum_size=(520, 400),
        )
        dialog.grab_set()
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        body = ttk.Frame(dialog, padding=12)
        body.grid(row=0, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        ttk.Label(
            body,
            text=f"فاکتور {invoice_id} | {invoice['party_name']} | "
                 f"{'فروش' if invoice['invoice_type'] == 'sale' else 'خرید'}",
            justify="right",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 8))
        date_row = ttk.Frame(body)
        date_row.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(date_row, text="تاریخ برگشت").pack(side="right", padx=4)
        date_var = tk.StringVar(value=self.invoice_date_var.get())
        ttk.Entry(date_row, textvariable=date_var, justify="right", width=16).pack(
            side="right", padx=4
        )
        ttk.Label(
            body, text="تعداد برگشتی را فقط برای ردیف‌های موردنظر وارد کنید."
        ).grid(row=2, column=0, sticky="ew", pady=(0, 6))
        lines_container = ttk.Frame(body)
        lines_container.grid(row=3, column=0, sticky="nsew")
        lines_container.columnconfigure(0, weight=1)
        lines_container.rowconfigure(0, weight=1)
        lines_canvas = tk.Canvas(lines_container, highlightthickness=0)
        lines_scrollbar = ttk.Scrollbar(
            lines_container, orient="vertical", command=lines_canvas.yview
        )
        lines_canvas.configure(yscrollcommand=lines_scrollbar.set)
        lines_canvas.grid(row=0, column=0, sticky="nsew")
        lines_scrollbar.grid(row=0, column=1, sticky="ns")
        lines_frame = ttk.Frame(lines_canvas)
        lines_window = lines_canvas.create_window(
            (0, 0), window=lines_frame, anchor="nw"
        )
        lines_frame.columnconfigure(0, weight=1)
        lines_frame.bind(
            "<Configure>",
            lambda _event: lines_canvas.configure(
                scrollregion=lines_canvas.bbox("all")
            ),
        )
        line_inputs = []
        line_widgets = []
        for line in available_lines:
            row = ttk.Frame(lines_frame, padding=6)
            row.grid(
                row=len(line_widgets), column=0, sticky="ew", pady=3
            )
            row.columnconfigure(0, weight=1)
            row.columnconfigure(1, weight=1)
            remaining = line["quantity"] - line["returned_quantity"]
            item_label = ttk.Label(
                row,
                text=f"{line['product_name']} | فاکتور: {line['quantity']} | "
                     f"قبلاً برگشت: {line['returned_quantity']} | "
                     f"مانده: {remaining} | قیمت واحد: {rial(line['unit_price'])}",
                justify="right",
            )
            item_label.grid(row=0, column=1, sticky="ew", padx=4)
            quantity_frame = ttk.Frame(row)
            quantity_frame.grid(row=0, column=0, sticky="e", padx=4)
            quantity_label = ttk.Label(quantity_frame, text="تعداد برگشتی")
            quantity_label.pack(side="right", padx=(0, 4))
            quantity_var = tk.StringVar(value="0")
            quantity_entry = self._amount_entry(
                quantity_frame,
                textvariable=quantity_var,
                justify="right",
                width=10,
            )
            quantity_entry.pack(side="right")
            line_widgets.append(
                (row, item_label, quantity_frame, quantity_label, quantity_entry)
            )
            line_inputs.append((line["id"], quantity_var))

        def layout_return_lines(event=None):
            width = (
                event.width
                if event is not None and event.widget is lines_canvas
                else lines_canvas.winfo_width()
            )
            lines_canvas.itemconfigure(lines_window, width=max(1, width))
            compact = width < INTERNAL_DIALOG_STACK_BREAKPOINT
            for row, item_label, quantity_frame, quantity_label, quantity_entry in line_widgets:
                item_label.configure(
                    wraplength=max(180, width - (36 if compact else 190))
                )
                if compact:
                    item_label.grid(
                        row=0, column=0, columnspan=2, sticky="ew", padx=4,
                        pady=(0, 4),
                    )
                    quantity_frame.grid(
                        row=1, column=0, columnspan=2, sticky="e", padx=4
                    )
                    quantity_label.pack(side="right", padx=(0, 4))
                    quantity_entry.pack(side="right")
                else:
                    item_label.grid(
                        row=0, column=1, sticky="ew", padx=4, pady=0
                    )
                    quantity_frame.grid(
                        row=0, column=0, sticky="e", padx=4
                    )
                    quantity_label.pack(side="right", padx=(0, 4))
                    quantity_entry.pack(side="right")

        def scroll_return_lines(event):
            if event.delta:
                units = -int(event.delta / 120) or (
                    -1 if event.delta > 0 else 1
                )
            else:
                units = -1 if event.num == 4 else 1
            lines_canvas.yview_scroll(units, "units")
            return "break"

        lines_canvas.bind("<Configure>", layout_return_lines)
        scroll_targets = [lines_canvas, lines_frame]
        for row, item_label, quantity_frame, quantity_label, quantity_entry in line_widgets:
            scroll_targets.extend(
                (row, item_label, quantity_frame, quantity_label, quantity_entry)
            )
        for widget in scroll_targets:
            widget.bind("<MouseWheel>", scroll_return_lines, add="+")
            widget.bind("<Button-4>", scroll_return_lines, add="+")
            widget.bind("<Button-5>", scroll_return_lines, add="+")

        def save_return():
            return_id = None
            try:
                selected_lines = []
                for line_id, variable in line_inputs:
                    quantity = parse_amount(
                        variable.get() or "0", "تعداد برگشتی"
                    )
                    if quantity > 0:
                        selected_lines.append((line_id, quantity))
                if not selected_lines:
                    raise ValueError("تعداد برگشتی را برای دست‌کم یک ردیف وارد کنید.")
                return_id = self.book.create_invoice_return(
                    invoice_id, date_var.get().strip(), selected_lines
                )
                self.book.post_invoice_return(return_id)
            except (AccountingError, ValueError) as error:
                if return_id is not None:
                    try:
                        self.book.delete_invoice_return_draft(return_id)
                    except AccountingError as cleanup_error:
                        error = ValueError(
                            f"{error}\nپیش‌نویس برگشت حذف نشد: {cleanup_error}"
                        )
                messagebox.showerror("ثبت برگشت", str(error), parent=dialog)
                return
            dialog.destroy()
            self.refresh_all()
            messagebox.showinfo(
                "ثبت برگشت", "برگشت با سند حسابداری ثبت شد؛ استرداد وجه را جداگانه ثبت کنید.",
                parent=self.root,
            )

        dialog_action_buttons = ttk.Frame(body)
        dialog_action_buttons.grid(
            row=4, column=0, sticky="ew", pady=(10, 0)
        )
        save_return_button = ttk.Button(
            dialog_action_buttons, text="ثبت برگشت", command=save_return
        )
        cancel_return_button = ttk.Button(
            dialog_action_buttons, text="انصراف", command=dialog.destroy
        )
        self._register_responsive_buttons(
            dialog_action_buttons, [save_return_button, cancel_return_button]
        )
        dialog.bind(
            "<Destroy>",
            lambda event: (
                self._remove_responsive_button_groups(dialog)
                if event.widget is dialog
                else None
            ),
            add="+",
        )

    def record_selected_invoice_return_payment(self):
        selection = self.invoice_returns_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "ثبت استرداد/دریافت", "یک برگشت نهایی‌شده را انتخاب کنید.",
                parent=self.root,
            )
            return
        try:
            return_id = int(selection[0])
            account_code = self.invoice_return_payment_accounts_by_label[
                self.invoice_return_payment_account_var.get()
            ]
            self.book.record_invoice_return_payment(
                return_id,
                self.invoice_return_payment_date_var.get().strip(),
                parse_amount(
                    self.invoice_return_payment_amount_var.get(),
                    "مبلغ استرداد/دریافت",
                ),
                account_code,
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("ثبت استرداد/دریافت", str(error), parent=self.root)
            return
        self.invoice_return_payment_amount_var.set("")
        self.refresh_all()
        messagebox.showinfo(
            "ثبت استرداد/دریافت", "تسویهٔ برگشت با سند حسابداری ثبت شد.",
            parent=self.root,
        )

    def _update_invoice_return_payment_status(self):
        selection = self.invoice_returns_tree.selection()
        if len(selection) != 1:
            self.invoice_return_payment_status_label.configure(
                text="یک برگشت نهایی‌شده را از فهرست انتخاب کنید."
            )
            return
        return_id = int(selection[0])
        returned = next(
            (row for row in self.book.invoice_returns() if row["id"] == return_id),
            None,
        )
        if returned is None or returned["status"] != "posted":
            self.invoice_return_payment_status_label.configure(
                text="برای برگشت پیش‌نویس امکان تسویه وجود ندارد."
            )
            return
        action = "استرداد به مشتری" if returned["invoice_type"] == "sale" else "دریافت از فروشنده"
        self.invoice_return_payment_status_label.configure(
            text=(
                f"برگشت {return_id} | مبلغ: {rial(returned['total'])} | "
                f"{action}: {rial(returned['paid'])} | "
                f"ماندهٔ قابل تسویه: {rial(returned['remaining'])}"
            )
        )

    def record_selected_invoice_payment(self):
        selection = self.invoices_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "ثبت تسویه", "یک فاکتور نهایی‌شده را انتخاب کنید.", parent=self.root
            )
            return
        try:
            invoice_id = int(selection[0])
            account_code = self.invoice_payment_accounts_by_label[
                self.invoice_payment_account_var.get()
            ]
            self.book.record_invoice_payment(
                invoice_id,
                self.invoice_payment_date_var.get().strip(),
                parse_amount(self.invoice_payment_amount_var.get(), "مبلغ تسویه"),
                account_code,
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("ثبت تسویه", str(error), parent=self.root)
            return
        self.invoice_payment_amount_var.set("")
        self.refresh_all()
        messagebox.showinfo(
            "ثبت تسویه", "دریافت/پرداخت با سند حسابداری ثبت شد.", parent=self.root
        )

    def _update_invoice_payment_status(self):
        selection = self.invoices_tree.selection()
        if len(selection) != 1:
            self.invoice_payment_status_label.configure(
                text="یک فاکتور نهایی‌شده را از فهرست انتخاب کنید."
            )
            return
        invoice_id = int(selection[0])
        invoice = next(
            (row for row in self.book.invoices() if row["id"] == invoice_id),
            None,
        )
        if invoice is None or invoice["status"] != "posted":
            self.invoice_payment_status_label.configure(
                text="برای فاکتور پیش‌نویس امکان تسویه وجود ندارد."
            )
            return
        self.invoice_payment_status_label.configure(
            text=(
                f"فاکتور {invoice_id} | کل: {rial(invoice['total'])} | "
                f"پرداخت‌شده: {rial(invoice['paid'])} | "
                f"ماندهٔ قابل تسویه: {rial(invoice['remaining'])}"
            )
        )

    def _build_bank_reconciliation(self):
        tab = self.bank_reconciliation_tab
        ttk.Label(tab, text="مغایرت‌گیری بانکی", style="Title.TLabel").pack(anchor="e")
        ttk.Label(
            tab,
            text=(
                "گردش‌ها فعلاً دستی ثبت می‌شوند؛ واریز مثبت و برداشت منفی است. "
                "برای نهایی‌سازی، همهٔ ردیف‌های صورت‌حساب باید با دفتر تطبیق داشته باشند."
            ),
            style="Muted.TLabel",
            justify="right",
        ).pack(anchor="e", pady=(3, 5))
        self.bank_setup_form = ttk.Frame(tab, style="Card.TFrame", padding=12)
        self.bank_setup_form.pack(fill="x", pady=8)
        self.bank_setup_fields = []
        self.bank_account_var = tk.StringVar()
        self.bank_period_start_var = tk.StringVar(value="1405/01/01")
        self.bank_statement_date_var = tk.StringVar(value="1405/01/31")
        self.bank_opening_balance_var = tk.StringVar(value="0")
        self.bank_closing_balance_var = tk.StringVar(value="0")
        setup_controls = (
            ("حساب بانکی", self.bank_account_var, "combo"),
            ("شروع دوره", self.bank_period_start_var, "date"),
            ("تاریخ صورت‌حساب", self.bank_statement_date_var, "date"),
            ("ماندهٔ آغازین (ریال)", self.bank_opening_balance_var, "amount"),
            ("ماندهٔ پایانی (ریال)", self.bank_closing_balance_var, "amount"),
        )
        for label, variable, control_type in setup_controls:
            label_widget = ttk.Label(
                self.bank_setup_form, text=label, style="Card.TLabel"
            )
            if control_type == "combo":
                widget = ttk.Combobox(
                    self.bank_setup_form,
                    textvariable=variable,
                    state="readonly",
                    justify="right",
                    width=28,
                )
                self.bank_account_combo = widget
            elif control_type == "amount":
                widget = self._amount_entry(
                    self.bank_setup_form,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            else:
                widget = ttk.Entry(
                    self.bank_setup_form,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            self.bank_setup_fields.append((label_widget, widget))
        self.bank_setup_button = ttk.Button(
            self.bank_setup_form,
            text="شروع مغایرت‌گیری",
            command=self.create_bank_reconciliation,
        )
        self._layout_form_fields(
            self.bank_setup_form, self.bank_setup_fields, 6, self.bank_setup_button
        )

        session_bar = ttk.Frame(tab)
        session_bar.pack(fill="x", pady=(0, 8))
        self.bank_reconciliation_bar = session_bar
        self.bank_reconciliation_label = ttk.Label(
            session_bar, text="دورهٔ فعال", style="Muted.TLabel"
        )
        self.bank_reconciliation_var = tk.StringVar()
        self.bank_reconciliation_combo = ttk.Combobox(
            session_bar,
            textvariable=self.bank_reconciliation_var,
            state="readonly",
            justify="right",
            width=44,
        )
        self._layout_bank_session_bar(self.root.winfo_width())
        self.bank_reconciliation_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._refresh_bank_reconciliation()
        )

        self.bank_line_form = ttk.Frame(tab, style="Card.TFrame", padding=10)
        self.bank_line_form.pack(fill="x", pady=(0, 8))
        self.bank_line_fields = []
        self.bank_line_date_var = tk.StringVar(value="1405/01/02")
        self.bank_line_description_var = tk.StringVar()
        self.bank_line_reference_var = tk.StringVar()
        self.bank_line_amount_var = tk.StringVar()
        self.bank_line_direction_var = tk.StringVar(value="واریز (+)")
        line_controls = (
            ("تاریخ تراکنش", self.bank_line_date_var, "date"),
            ("شرح", self.bank_line_description_var, "text"),
            ("شماره پیگیری", self.bank_line_reference_var, "text"),
            ("مبلغ (ریال)", self.bank_line_amount_var, "amount"),
            ("جهت", self.bank_line_direction_var, "direction"),
        )
        for label, variable, control_type in line_controls:
            label_widget = ttk.Label(
                self.bank_line_form, text=label, style="Card.TLabel"
            )
            if control_type == "amount":
                widget = self._amount_entry(
                    self.bank_line_form,
                    textvariable=variable,
                    justify="right",
                    width=16,
                )
            elif control_type == "direction":
                widget = ttk.Combobox(
                    self.bank_line_form,
                    textvariable=variable,
                    values=("واریز (+)", "برداشت (-)"),
                    state="readonly",
                    justify="right",
                    width=14,
                )
            else:
                widget = ttk.Entry(
                    self.bank_line_form,
                    textvariable=variable,
                    justify="right",
                    width=20,
                )
            self.bank_line_fields.append((label_widget, widget))
        self.bank_line_add_button = ttk.Button(
            self.bank_line_form,
            text="افزودن تراکنش صورت‌حساب",
            command=self.add_bank_statement_line,
        )
        self._layout_form_fields(
            self.bank_line_form, self.bank_line_fields, 6, self.bank_line_add_button
        )

        self.bank_reconciliation_summary = ttk.Label(
            tab,
            text="برای شروع، حساب و بازهٔ صورت‌حساب را وارد کنید.",
            style="Muted.TLabel",
            justify="right",
        )
        self.bank_reconciliation_summary.pack(anchor="e", pady=(0, 6))
        tables = ttk.Frame(tab)
        tables.pack(fill="both", expand=True)
        statement_frame = ttk.Frame(tables)
        statement_frame.pack(side="right", fill="both", expand=True, padx=(0, 5))
        book_frame = ttk.Frame(tables)
        book_frame.pack(side="left", fill="both", expand=True, padx=(5, 0))
        ttk.Label(statement_frame, text="تراکنش‌های صورت‌حساب", style="SubTitle.TLabel").pack(
            anchor="e", pady=(0, 4)
        )
        ttk.Label(book_frame, text="سطرهای دفتر بانک", style="SubTitle.TLabel").pack(
            anchor="e", pady=(0, 4)
        )
        self.bank_statement_tree = self._make_tree(
            statement_frame,
            (
                ("date", "تاریخ", 100),
                ("description", "شرح", 200),
                ("reference", "پیگیری", 110),
                ("amount", "مبلغ", 140),
                ("status", "وضعیت", 100),
            ),
            height=8,
        )
        self.bank_book_tree = self._make_tree(
            book_frame,
            (
                ("date", "تاریخ", 100),
                ("voucher", "سند", 75),
                ("description", "شرح سند", 190),
                ("amount", "مبلغ", 140),
                ("status", "وضعیت", 100),
            ),
            height=8,
        )
        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=(8, 0))
        bank_action_buttons = ttk.Frame(actions)
        bank_action_buttons.pack(fill="x")
        match_bank_button = ttk.Button(
            bank_action_buttons,
            text="تطبیق ردیف‌های انتخاب‌شده",
            command=self.match_selected_bank_lines,
        )
        unmatch_bank_button = ttk.Button(
            bank_action_buttons,
            text="لغو تطبیق ردیف",
            command=self.unmatch_selected_bank_line,
        )
        delete_bank_line_button = ttk.Button(
            bank_action_buttons,
            text="حذف ردیف بدون تطبیق",
            command=self.delete_selected_bank_line,
        )
        complete_reconciliation_button = ttk.Button(
            bank_action_buttons,
            text="نهایی‌سازی دوره",
            style="Primary.TButton",
            command=self.complete_bank_reconciliation,
        )
        self._register_responsive_buttons(
            bank_action_buttons,
            [
                match_bank_button,
                unmatch_bank_button,
                delete_bank_line_button,
                complete_reconciliation_button,
            ],
        )

    def create_bank_reconciliation(self):
        try:
            account_code = self.bank_account_by_label[
                self.bank_account_var.get()
            ]
            reconciliation_id = self.book.create_bank_reconciliation(
                account_code,
                self.bank_period_start_var.get().strip(),
                self.bank_statement_date_var.get().strip(),
                parse_signed_amount(
                    self.bank_opening_balance_var.get(), "ماندهٔ آغازین"
                ),
                parse_signed_amount(
                    self.bank_closing_balance_var.get(), "ماندهٔ پایانی"
                ),
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("شروع مغایرت‌گیری", str(error), parent=self.root)
            return
        self.refresh_all()
        created_label = next(
            (
                label for label, value in self.bank_reconciliation_by_label.items()
                if value == reconciliation_id
            ),
            "",
        )
        self.bank_reconciliation_var.set(created_label)
        self._refresh_bank_reconciliation()

    def add_bank_statement_line(self):
        try:
            reconciliation_id = self.bank_reconciliation_by_label[
                self.bank_reconciliation_var.get()
            ]
            amount = parse_amount(self.bank_line_amount_var.get(), "مبلغ تراکنش")
            if self.bank_line_direction_var.get() == "برداشت (-)":
                amount = -amount
            self.book.add_bank_statement_line(
                reconciliation_id,
                self.bank_line_date_var.get().strip(),
                self.bank_line_description_var.get(),
                amount,
                self.bank_line_reference_var.get(),
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("افزودن تراکنش", str(error), parent=self.root)
            return
        self.bank_line_description_var.set("")
        self.bank_line_reference_var.set("")
        self.bank_line_amount_var.set("")
        self._refresh_bank_reconciliation()

    def match_selected_bank_lines(self):
        statement_selection = self.bank_statement_tree.selection()
        book_selection = self.bank_book_tree.selection()
        if len(statement_selection) != 1 or len(book_selection) != 1:
            messagebox.showerror(
                "تطبیق بانکی",
                "یک ردیف از صورت‌حساب و یک سطر از دفتر را انتخاب کنید.",
                parent=self.root,
            )
            return
        try:
            reconciliation_id = self.bank_reconciliation_by_label[
                self.bank_reconciliation_var.get()
            ]
            self.book.match_bank_statement_line(
                reconciliation_id,
                int(statement_selection[0]),
                int(book_selection[0]),
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("تطبیق بانکی", str(error), parent=self.root)
            return
        self._refresh_bank_reconciliation()

    def unmatch_selected_bank_line(self):
        selection = self.bank_statement_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "لغو تطبیق",
                "یک ردیف صورت‌حساب را انتخاب کنید.",
                parent=self.root,
            )
            return
        try:
            reconciliation_id = self.bank_reconciliation_by_label[
                self.bank_reconciliation_var.get()
            ]
            self.book.unmatch_bank_statement_line(
                reconciliation_id, int(selection[0])
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("لغو تطبیق", str(error), parent=self.root)
            return
        self._refresh_bank_reconciliation()

    def delete_selected_bank_line(self):
        selection = self.bank_statement_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "حذف ردیف بانکی",
                "یک ردیف صورت‌حساب را انتخاب کنید.",
                parent=self.root,
            )
            return
        try:
            reconciliation_id = self.bank_reconciliation_by_label[
                self.bank_reconciliation_var.get()
            ]
            self.book.delete_bank_statement_line(
                reconciliation_id, int(selection[0])
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("حذف ردیف بانکی", str(error), parent=self.root)
            return
        self._refresh_bank_reconciliation()

    def complete_bank_reconciliation(self):
        try:
            reconciliation_id = self.bank_reconciliation_by_label[
                self.bank_reconciliation_var.get()
            ]
            self.book.complete_bank_reconciliation(reconciliation_id)
        except (KeyError, AccountingError) as error:
            messagebox.showerror("نهایی‌سازی مغایرت‌گیری", str(error), parent=self.root)
            return
        self._refresh_bank_reconciliation()
        messagebox.showinfo(
            "مغایرت‌گیری بانکی",
            "دوره با موفقیت نهایی شد.",
            parent=self.root,
        )

    def _refresh_bank_reconciliation(self):
        self.bank_statement_tree.delete(*self.bank_statement_tree.get_children())
        self.bank_book_tree.delete(*self.bank_book_tree.get_children())
        reconciliation_id = self.bank_reconciliation_by_label.get(
            self.bank_reconciliation_var.get()
        )
        if reconciliation_id is None:
            self.bank_reconciliation_summary.configure(
                text="برای شروع، حساب و بازهٔ صورت‌حساب را وارد کنید."
            )
            return
        reconciliation = self.book.bank_reconciliation(reconciliation_id)
        statement_lines = self.book.bank_statement_lines(reconciliation_id)
        book_lines = self.book.bank_book_lines(reconciliation_id)
        statement_total = reconciliation["opening_balance"] + sum(
            line["amount"] for line in statement_lines
        )
        book_total = self.book.bank_ledger_balance(reconciliation_id)
        unmatched_statement = 0
        unmatched_book = 0
        unmatched_book_amount = 0
        for line in statement_lines:
            matched = line["matched_voucher_line_id"] is not None
            unmatched_statement += not matched
            self.bank_statement_tree.insert(
                "",
                "end",
                iid=str(line["id"]),
                values=(
                    line["transaction_date"],
                    line["description"],
                    line["reference"] or "—",
                    signed_rial(line["amount"]),
                    "تطبیق‌شده" if matched else "بدون تطبیق",
                ),
            )
        for line in book_lines:
            matched = line["matched_statement_line_id"] is not None
            unmatched_book += not matched
            if not matched:
                unmatched_book_amount += line["amount"]
            self.bank_book_tree.insert(
                "",
                "end",
                iid=str(line["voucher_line_id"]),
                values=(
                    line["date"],
                    line["voucher_id"],
                    line["description"],
                    signed_rial(line["amount"]),
                    "تطبیق‌شده" if matched else "معلق در دفتر",
                ),
            )
        status = "نهایی‌شده" if reconciliation["status"] == "completed" else "باز"
        adjusted_book_total = book_total - unmatched_book_amount
        self.bank_reconciliation_summary.configure(
            text=(
                f"وضعیت: {status} | ماندهٔ محاسبه‌شده از صورت‌حساب: "
                f"{signed_rial(statement_total)} | ماندهٔ پایانی ثبت‌شده: "
                f"{signed_rial(reconciliation['closing_balance'])} | ماندهٔ دفتر: "
                f"{signed_rial(book_total)} | ماندهٔ تعدیل‌شدهٔ دفتر: "
                f"{signed_rial(adjusted_book_total)} | اختلاف تعدیل‌شده: "
                f"{signed_rial(statement_total - adjusted_book_total)} | "
                f"تراکنش بانکی بدون تطبیق: {unmatched_statement} | "
                f"سطر دفتر معلق: {unmatched_book}"
            )
        )

    def _on_invoice_type_changed(self):
        if hasattr(self, "invoice_party_combo"):
            self._update_invoice_party_choices()
            self._update_invoice_product_choices()
            self._suggest_invoice_price()

    def _update_invoice_party_choices(self):
        active_type = "sale" if self.invoice_type_var.get() == "فروش" else "purchase"
        party_type = "customer" if active_type == "sale" else "supplier"
        labels = [
            label for label in self.parties_by_label
            if (party_type == "customer" and "مشتری" in label)
            or (party_type == "supplier" and "فروشنده" in label)
        ]
        self.invoice_party_combo["values"] = labels
        if self.invoice_party_var.get() not in labels:
            self.invoice_party_var.set(labels[0] if labels else "")

    def _suggest_invoice_price(self, _event=None):
        product_id = self.products_by_label.get(self.invoice_product_var.get())
        if product_id is None:
            return
        product = self.products_by_id[product_id]
        price_key = "sale_price" if self.invoice_type_var.get() == "فروش" else "purchase_price"
        self.invoice_price_var.set(
            format_numeric_input(str(product[price_key]))[0]
        )

    def _update_invoice_product_choices(self):
        if not hasattr(self, "products_by_id"):
            return
        labels = list(self.products_by_label)
        self.invoice_product_combo["values"] = labels
        if self.invoice_product_var.get() not in labels:
            self.invoice_product_var.set(labels[0] if labels else "")

    def add_invoice_line(self):
        try:
            product_id = self.products_by_label[self.invoice_product_var.get()]
            quantity = parse_amount(self.invoice_quantity_var.get(), "تعداد")
            unit_price = parse_amount(self.invoice_price_var.get(), "قیمت واحد")
            if quantity <= 0:
                raise ValueError("تعداد باید بیشتر از صفر باشد.")
        except (KeyError, ValueError) as error:
            messagebox.showerror("ردیف فاکتور", str(error), parent=self.root)
            return

        product = self.products_by_id[product_id]
        self.pending_invoice_lines.append((product_id, quantity, unit_price))
        self.invoice_lines_tree.insert(
            "",
            "end",
            values=(
                f"{product['code']} | {product['name']}",
                f"{quantity:,} {product['unit']}",
                rial(unit_price),
                rial(quantity * unit_price),
            ),
        )
        self.invoice_quantity_var.set("")
        self._update_invoice_total()

    def remove_invoice_line(self):
        selection = self.invoice_lines_tree.selection()
        if not selection:
            return
        indices = sorted(
            (self.invoice_lines_tree.index(item) for item in selection),
            reverse=True,
        )
        children = self.invoice_lines_tree.get_children()
        for index in indices:
            self.invoice_lines_tree.delete(children[index])
            del self.pending_invoice_lines[index]
        self._update_invoice_total()

    def _update_invoice_total(self):
        subtotal = sum(quantity * price for _, quantity, price in self.pending_invoice_lines)
        try:
            discount = parse_amount(self.invoice_discount_var.get() or "0", "تخفیف")
            if discount > subtotal:
                raise ValueError("تخفیف از جمع ردیف‌ها بیشتر است.")
            vat_rate = parse_rate(self._setting_value("vat_rate_percent", "10"), "نرخ ارزش افزوده")
            vat_amount = (
                vat_calculation(subtotal - discount, vat_rate)["tax"]
                if self.invoice_taxable_var.get()
                else 0
            )
        except ValueError:
            self.invoice_total_label.configure(text="تخفیف یا نرخ واردشده معتبر نیست.")
            return
        total = subtotal - discount + vat_amount
        self.invoice_total_label.configure(
            text=(
                f"جمع: {rial(subtotal)}  |  تخفیف: {rial(discount)}  |  "
                f"ارزش افزوده: {rial(vat_amount)}  |  نهایی: {rial(total)}"
            )
        )

    def save_invoice(self):
        invoice_id = None
        try:
            if not self.pending_invoice_lines:
                raise ValueError("برای ثبت فاکتور، دست‌کم یک ردیف کالا اضافه کنید.")
            invoice_type = "sale" if self.invoice_type_var.get() == "فروش" else "purchase"
            party = self.parties_by_label.get(self.invoice_party_var.get())
            if party is None:
                party_type_label = "مشتری" if invoice_type == "sale" else "فروشنده"
                raise ValueError(
                    f"برای ثبت فاکتور {'فروش' if invoice_type == 'sale' else 'خرید'} "
                    f"باید یک {party_type_label} انتخاب کنید. اگر فهرست طرف حساب خالی است، "
                    f"ابتدا از بخش «طرف‌های حساب» یک {party_type_label} ثبت کنید."
                )
            discount = parse_amount(self.invoice_discount_var.get() or "0", "تخفیف کل")
            vat_rate = (
                parse_rate(self._setting_value("vat_rate_percent", "10"), "نرخ ارزش افزوده")
                if self.invoice_taxable_var.get()
                else Decimal(0)
            )
            settlement_mode = getattr(
                self, "invoice_settlement_mode_var", None
            )
            settlement_mode_value = (
                settlement_mode.get() if settlement_mode is not None else "نسیه"
            )
            if settlement_mode_value == "چکی":
                if not self.invoice_check_number_var.get().strip():
                    raise ValueError("برای تسویهٔ چکی، شمارهٔ چک الزامی است.")
                if not self.invoice_check_due_date_var.get().strip():
                    raise ValueError("برای تسویهٔ چکی، تاریخ سررسید الزامی است.")
            if invoice_type == "sale":
                available_by_product = {
                    product["id"]: product["stock"]
                    for product in self.products_by_id.values()
                    if product["item_type"] == "goods"
                }
                requested_by_product: dict[int, int] = {}
                for product_id, quantity, _ in self.pending_invoice_lines:
                    if self.products_by_id[product_id]["item_type"] != "goods":
                        continue
                    requested_by_product[product_id] = (
                        requested_by_product.get(product_id, 0) + quantity
                    )
                if any(
                    requested > available_by_product.get(product_id, 0)
                    for product_id, requested in requested_by_product.items()
                ):
                    raise ValueError("موجودی یکی از کالاها برای این فاکتور کافی نیست.")
            invoice_id = self.book.create_invoice(
                invoice_type,
                self.invoice_date_var.get().strip(),
                party,
                self.pending_invoice_lines,
                discount_amount=discount,
                vat_rate_percent=vat_rate,
            )
            self.book.post_invoice(invoice_id)
            if settlement_mode_value == "نقدی":
                settlement_account_code = "1002"
                for account_code in self.invoice_payment_accounts_by_label.values():
                    if account_code.startswith("1001") or account_code == "1002":
                        settlement_account_code = account_code
                        break
                invoice = next(
                    row for row in self.book.invoices() if row["id"] == invoice_id
                )
                cash_amount = invoice["total"]
                self.book.record_invoice_payment(
                    invoice_id,
                    self.invoice_date_var.get().strip(),
                    cash_amount,
                    settlement_account_code,
                )
            elif settlement_mode_value == "چکی":
                check_amount = (
                    parse_amount(
                        self.invoice_check_amount_var.get()
                        if self.invoice_check_amount_var.get()
                        else "0",
                        "مبلغ چک",
                    )
                )
                invoice = next(
                    row for row in self.book.invoices() if row["id"] == invoice_id
                )
                if check_amount == 0:
                    check_amount = invoice["total"]
                bank_account_code = "1002"
                if hasattr(self, "check_bank_account_by_label"):
                    selected_bank = self.check_bank_account_var.get()
                    bank_account_code = self.check_bank_account_by_label.get(
                        selected_bank, "1002"
                    )
                self.book.record_invoice_check_payment(
                    invoice_id,
                    self.invoice_date_var.get().strip(),
                    check_amount,
                    self.invoice_check_number_var.get(),
                    self.invoice_check_due_date_var.get().strip(),
                    bank_account_code,
                    self.invoice_check_bank_name_var.get(),
                )
        except (KeyError, AccountingError, ValueError) as error:
            if invoice_id is not None:
                try:
                    self.book.delete_invoice_draft(invoice_id)
                except AccountingError as cleanup_error:
                    posted_invoice = next(
                        (
                            invoice for invoice in self.book.invoices()
                            if invoice["id"] == invoice_id
                        ),
                        None,
                    )
                    if posted_invoice and posted_invoice["status"] == "posted":
                        self.refresh_all()
                        error = ValueError(
                            f"{error}\nفاکتور {invoice_id} ثبت نهایی شده، اما تسویهٔ آن انجام نشد. "
                            "اطلاعات فاکتور و موجودی حفظ شده‌اند؛ از بخش تسویهٔ فاکتورها "
                            "دریافت یا پرداخت را دوباره ثبت کنید."
                        )
                    else:
                        error = ValueError(
                            f"{error}\nپیش‌نویس فاکتور حذف نشد: {cleanup_error}"
                        )
            messagebox.showerror("ثبت فاکتور", str(error), parent=self.root)
            return
        self.pending_invoice_lines.clear()
        self.invoice_lines_tree.delete(*self.invoice_lines_tree.get_children())
        self.invoice_quantity_var.set("")
        self.invoice_price_var.set("")
        self.invoice_discount_var.set("0")
        self.invoice_taxable_var.set(False)
        if hasattr(self, "invoice_settlement_mode_var"):
            self.invoice_settlement_mode_var.set("نسیه")
        if hasattr(self, "invoice_check_number_var"):
            self.invoice_check_number_var.set("")
        if hasattr(self, "invoice_check_due_date_var"):
            self.invoice_check_due_date_var.set("1405/01/01")
        if hasattr(self, "invoice_check_amount_var"):
            self.invoice_check_amount_var.set("")
        if hasattr(self, "invoice_check_bank_name_var"):
            self.invoice_check_bank_name_var.set("")
        self._update_invoice_total()
        self.refresh_all()
        messagebox.showinfo("ثبت فاکتور", "فاکتور ثبت و سند حسابداری آن صادر شد.", parent=self.root)

    def _build_checks(self):
        tab = self.checks_tab
        ttk.Label(tab, text="مدیریت چک و اسناد دریافتنی/پرداختنی", style="Title.TLabel").pack(anchor="e")
        ttk.Label(
            tab,
            text="ثبت چک‌های دریافتنی و پرداختی، تاریخ سررسید، وصول/پرداخت، برگشت و لغو.",
            style="Muted.TLabel",
        ).pack(anchor="e")

        form = ttk.Frame(tab, style="Card.TFrame", padding=14)
        form.pack(fill="x", pady=(10, 8))
        self.check_direction_var = tk.StringVar(value="دریافتی")
        self.check_party_var = tk.StringVar()
        self.check_number_var = tk.StringVar()
        self.check_due_date_var = tk.StringVar(value="1405/01/01")
        self.check_amount_var = tk.StringVar()
        self.check_bank_name_var = tk.StringVar()
        self.check_bank_account_var = tk.StringVar()
        self.check_description_var = tk.StringVar()
        self.check_action_date_var = tk.StringVar(value="1405/01/01")
        self.check_direction_var.trace_add("write", lambda *_args: self.refresh_all())

        controls = (
            ("جهت", self.check_direction_var, ("دریافتی", "پرداختی"), "readonly"),
            ("طرف حساب", self.check_party_var, [], "readonly"),
            ("شماره چک", self.check_number_var, None, "normal"),
            ("سررسید", self.check_due_date_var, None, "normal"),
            ("مبلغ", self.check_amount_var, None, "amount"),
            ("بانک", self.check_bank_name_var, None, "normal"),
            ("حساب بانکی", self.check_bank_account_var, [], "readonly"),
            ("شرح", self.check_description_var, None, "normal"),
        )
        fields = []
        party_combo = None
        bank_combo = None
        for label, variable, values, state in controls:
            label_widget = ttk.Label(form, text=label, style="Card.TLabel")
            if state == "amount":
                widget = self._amount_entry(form, textvariable=variable, justify="right", width=18)
            elif values is not None:
                widget = ttk.Combobox(
                    form, textvariable=variable, values=values, state=state,
                    justify="right", width=18,
                )
                if label == "طرف حساب":
                    party_combo = widget
                elif label == "حساب بانکی":
                    bank_combo = widget
            else:
                widget = ttk.Entry(form, textvariable=variable, justify="right", width=18)
            fields.append((label_widget, widget))

        self.check_party_combo = party_combo
        self.check_bank_account_combo = bank_combo
        self.check_register_button = ttk.Button(
            form,
            text="ثبت چک",
            style="Primary.TButton",
            command=self.register_check,
        )
        self.check_form = form
        self.check_form_fields = fields
        self._layout_form_fields(form, fields, 4, self.check_register_button)

        actions = ttk.Frame(tab, style="Card.TFrame", padding=10)
        actions.pack(fill="x", pady=(0, 8))
        date_action = ttk.Frame(actions, style="CardContent.TFrame")
        date_action.pack(fill="x", pady=(0, 6))
        ttk.Label(
            date_action, text="تاریخ اقدام", style="Card.TLabel"
        ).pack(side="right", padx=(8, 4))
        ttk.Entry(
            date_action,
            textvariable=self.check_action_date_var,
            justify="right",
            width=14,
        ).pack(side="right")
        check_action_buttons = ttk.Frame(actions, style="CardContent.TFrame")
        check_action_buttons.pack(fill="x")
        check_buttons = (
            ttk.Button(
                check_action_buttons,
                text="وصول/پرداخت",
                command=self.settle_selected_check,
            ),
            ttk.Button(
                check_action_buttons,
                text="برگشت",
                command=self.return_selected_check,
            ),
            ttk.Button(
                check_action_buttons,
                text="لغو چک در انتظار",
                command=self.cancel_selected_check,
            ),
        )
        self._register_responsive_buttons(check_action_buttons, check_buttons)

        self.checks_tree = self._make_tree(
            tab,
            (
                ("id", "شماره", 70),
                ("direction", "جهت", 90),
                ("party", "طرف حساب", 180),
                ("check_number", "شماره چک", 120),
                ("due_date", "سررسید", 120),
                ("amount", "مبلغ", 150),
                ("bank", "بانک", 130),
                ("status", "وضعیت", 100),
            ),
            height=12,
        )

    def register_check(self):
        try:
            direction = "received" if self.check_direction_var.get() == "دریافتی" else "issued"
            party_id = self.check_parties_by_label[self.check_party_var.get()]
            bank_account_code = self.check_bank_account_by_label.get(
                self.check_bank_account_var.get(), "1002"
            )
            amount = parse_amount(self.check_amount_var.get(), "مبلغ چک")
            check_id = self.book.register_check(
                direction,
                party_id,
                self.check_number_var.get(),
                self.check_due_date_var.get().strip(),
                amount,
                self.check_bank_name_var.get(),
                bank_account_code,
                self.check_description_var.get(),
            )
        except (KeyError, AccountingError, ValueError) as error:
            messagebox.showerror("ثبت چک", str(error), parent=self.root)
            return
        self.check_number_var.set("")
        self.check_amount_var.set("")
        self.check_bank_name_var.set("")
        self.check_description_var.set("")
        self.refresh_all()
        messagebox.showinfo("ثبت چک", f"چک با شمارهٔ پیگیری {check_id} ثبت شد.", parent=self.root)

    def _selected_check_id(self) -> int:
        selection = self.checks_tree.selection()
        if not selection:
            raise AccountingError("ابتدا یک ردیف چک را انتخاب کنید.")
        values = self.checks_tree.item(selection[0], "values")
        return int(values[0])

    def settle_selected_check(self):
        try:
            check_id = self._selected_check_id()
            self.book.settle_check(check_id, self.check_action_date_var.get().strip())
        except (AccountingError, ValueError) as error:
            messagebox.showerror("وصول/پرداخت چک", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo("وصول/پرداخت چک", "اقدام چک با موفقیت ثبت شد.", parent=self.root)

    def return_selected_check(self):
        try:
            check_id = self._selected_check_id()
            self.book.return_check(check_id, self.check_action_date_var.get().strip())
        except (AccountingError, ValueError) as error:
            messagebox.showerror("برگشت چک", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo("برگشت چک", "برگشت چک ثبت شد.", parent=self.root)

    def cancel_selected_check(self):
        try:
            check_id = self._selected_check_id()
            self.book.cancel_check(check_id)
        except AccountingError as error:
            messagebox.showerror("لغو چک", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo("لغو چک", "چک در انتظار لغو شد.", parent=self.root)

    def _refresh_checks(self):
        status_names = {
            "pending": "در انتظار",
            "deposited": "واریز شده",
            "paid": "وصول/پرداخت شده",
            "returned": "برگشت خورده",
            "cancelled": "لغو شده",
        }
        self.checks_tree.delete(*self.checks_tree.get_children())
        for check in self.book.checks():
            self.checks_tree.insert(
                "",
                "end",
                values=(
                    check["id"],
                    "دریافتی" if check["direction"] == "received" else "پرداختی",
                    check["party_name"],
                    check["check_number"],
                    check["due_date"],
                    f"{check['amount']:,.0f}",
                    check["bank_name"] or check["bank_account_name"],
                    status_names[check["status"]],
                ),
            )

    def _build_online_sources(self):
        page = self.online_sources_tab
        ttk.Label(
            page,
            text="مرکز منابع رسمی",
            style="Title.TLabel",
        ).pack(anchor="e")
        ttk.Label(
            page,
            text=(
                "نرخ مرجع ارز و متن منابع مالیاتی را مستقیم و فقط با درخواست شما بررسی کنید. "
                "اطلاعات شرکت، فاکتورها و طرف‌های حساب از این صفحه ارسال نمی‌شوند."
            ),
            style="Muted.TLabel",
            justify="right",
            wraplength=900,
        ).pack(anchor="e", pady=(4, 12))

        actions = ttk.Frame(page, style="Card.TFrame", padding=12)
        actions.pack(fill="x", pady=(0, 10))
        ttk.Label(
            actions,
            text="دریافت فقط خواندنی است؛ تغییر قوانین یا نرخ‌ها باید پس از بررسی شما دستی انجام شود.",
            style="Card.TLabel",
            justify="right",
            wraplength=850,
        ).pack(anchor="e", pady=(0, 8))
        button_row = ttk.Frame(actions, style="CardContent.TFrame")
        button_row.pack(fill="x")
        self.online_rates_button = ttk.Button(
            button_row,
            text="دریافت نرخ ارز از ECB",
            style="Primary.TButton",
            command=self.check_reference_rates_online,
        )
        self.online_tax_sources_button = ttk.Button(
            button_row,
            text="بررسی متن منابع مالیاتی",
            command=self.check_tax_sources_online,
        )
        self.open_online_source_button = ttk.Button(
            button_row,
            text="بازکردن منبع انتخابی",
            command=self.open_selected_online_source,
        )
        self._register_responsive_buttons(
            button_row,
            (
                self.online_rates_button,
                self.online_tax_sources_button,
                self.open_online_source_button,
            ),
            wide_columns=3,
        )
        self.online_sources_status_var = tk.StringVar(
            value="منابع هنوز در این نشست بررسی نشده‌اند."
        )
        ttk.Label(
            actions,
            textvariable=self.online_sources_status_var,
            style="Muted.TLabel",
            justify="right",
            wraplength=850,
        ).pack(anchor="e", pady=(8, 0))

        ttk.Label(
            page,
            text="منابع ثبت‌شده",
            style="SubTitle.TLabel",
        ).pack(anchor="e", pady=(4, 6))
        self.online_sources_tree = self._make_tree(
            page,
            (
                ("name", "نام منبع", 260),
                ("kind", "کاربرد", 160),
                ("domain", "دامنه", 240),
                ("status", "وضعیت بررسی", 220),
            ),
            height=12,
        )
        self.online_sources_tree.bind(
            "<<TreeviewSelect>>", lambda _event: self._update_open_source_button()
        )
        ttk.Label(
            page,
            text=(
                "آدرس‌های تنظیم‌شده فقط از HTTPS و دامنه‌های مجاز دریافت می‌شوند. "
                "محتوای اینترنتی ممکن است ناقص یا تغییرکرده باشد؛ متن منبع را با مرجع قانونی تطبیق دهید."
            ),
            style="Muted.TLabel",
            justify="right",
            wraplength=900,
        ).pack(anchor="e", pady=(8, 0))
        self._refresh_online_sources()

    def _online_source_records(self) -> list[dict[str, str]]:
        records = [
            {
                "name": "بانک مرکزی اروپا (ECB)",
                "kind": "نرخ مرجع ارز",
                "url": ECB_RATES_URL,
            }
        ]
        tax_sources_by_url: dict[str, set[str]] = {}
        for setting in self.book.tax_settings().values():
            source_url = setting["source_url"].strip()
            source_name = setting["source_name"].strip()
            if source_url:
                tax_sources_by_url.setdefault(source_url, set()).add(source_name)
        for source_url, source_names in sorted(tax_sources_by_url.items()):
            records.append(
                {
                    "name": " / ".join(sorted(source_names)) or "مأخذ تنظیم‌شده",
                    "kind": "قوانین، مالیات و بیمه",
                    "url": source_url,
                }
            )
        return records

    def _refresh_online_sources(self):
        if not hasattr(self, "online_sources_tree"):
            return
        selected_urls = {
            self.online_sources_by_id[iid]["url"]
            for iid in self.online_sources_tree.selection()
            if iid in getattr(self, "online_sources_by_id", {})
        }
        self.online_sources_tree.delete(
            *self.online_sources_tree.get_children()
        )
        self.online_sources_by_id = {}
        for index, record in enumerate(self._online_source_records()):
            source_url = record["url"]
            parsed = urlparse(source_url)
            domain = parsed.hostname or "نشانی نامعتبر"
            previous = self._online_source_status.get(source_url)
            if previous:
                status = f"{previous[0]} | {previous[1]}"
            elif is_trusted_source_url(source_url):
                status = "هنوز بررسی نشده"
            else:
                status = "دامنهٔ HTTPS مجاز نیست"
            iid = str(index)
            self.online_sources_by_id[iid] = record
            self.online_sources_tree.insert(
                "",
                "end",
                iid=iid,
                values=(record["name"], record["kind"], domain, status),
            )
            if source_url in selected_urls:
                self.online_sources_tree.selection_add(iid)
        self._update_open_source_button()

    def _update_open_source_button(self):
        if not hasattr(self, "open_online_source_button"):
            return
        selection = self.online_sources_tree.selection()
        self.open_online_source_button.configure(
            state="normal" if len(selection) == 1 else "disabled"
        )

    def open_selected_online_source(self):
        selection = self.online_sources_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "بازکردن منبع",
                "ابتدا یک منبع را از فهرست انتخاب کنید.",
                parent=self.root,
            )
            return
        record = self.online_sources_by_id[selection[0]]
        source_url = record["url"]
        if not is_trusted_source_url(source_url):
            messagebox.showerror(
                "بازکردن منبع",
                "این نشانی HTTPS یا دامنهٔ آن در فهرست منابع مجاز نیست.",
                parent=self.root,
            )
            return
        if not webbrowser.open(source_url, new=2):
            messagebox.showerror(
                "بازکردن منبع",
                "مرورگر نتوانست منبع را باز کند. نشانی را از فهرست بررسی کنید.",
                parent=self.root,
            )

    def _set_online_source_status(
        self, source_urls: tuple[str, ...], state: str, checked_at: str
    ):
        if not hasattr(self, "_online_source_status"):
            self._online_source_status = {}
        for source_url in source_urls:
            self._online_source_status[source_url] = (state, checked_at)
        if hasattr(self, "online_sources_tree"):
            self._refresh_online_sources()

    def _drain_ui_callbacks(self):
        while True:
            try:
                callback = self._ui_callback_queue.get_nowait()
            except queue.Empty:
                break
            callback()
        if self.root.winfo_exists():
            self.root.after(75, self._drain_ui_callbacks)

    def _start_online_request(
        self,
        request_key: str,
        buttons: tuple[ttk.Button, ...],
        status_var: tk.StringVar,
        loading_text: str,
        task,
        on_success,
        error_title: str,
        source_urls: tuple[str, ...],
    ):
        if request_key in self._online_request_in_progress:
            status_var.set("این درخواست در حال اجراست؛ کمی صبر کنید.")
            return
        self._online_request_in_progress.add(request_key)
        for button in buttons:
            button.configure(state="disabled")
        status_var.set(loading_text)
        self._set_online_source_status(source_urls, "در حال دریافت", "اکنون")

        def finish_error(error: Exception):
            self._online_request_in_progress.discard(request_key)
            for button in buttons:
                button.configure(state="normal")
            checked_at = datetime.now().astimezone().strftime("%Y/%m/%d %H:%M")
            status_var.set(f"دریافت ناموفق بود: {error}")
            self._set_online_source_status(source_urls, "دریافت ناموفق", checked_at)
            messagebox.showerror(error_title, str(error), parent=self.root)

        def retrieve():
            try:
                result = task()
            except (OSError, ValueError, RuntimeError) as error:
                self._ui_callback_queue.put(
                    lambda error=error: finish_error(error)
                )
                return

            def finish_success():
                self._online_request_in_progress.discard(request_key)
                for button in buttons:
                    button.configure(state="normal")
                on_success(result)

            self._ui_callback_queue.put(finish_success)

        try:
            threading.Thread(
                target=retrieve,
                name=f"hesabino-{request_key}",
                daemon=True,
            ).start()
        except RuntimeError as error:
            finish_error(error)

    def _build_calculators(self):
        tab = self.calculator_tab
        ttk.Label(tab, text="محاسبات و ابزارهای آموزشی", style="Title.TLabel").pack(anchor="e")
        ttk.Label(
            tab,
            text="نرخ‌ها را خودتان وارد کنید؛ خروجی محاسبهٔ آموزشی است و جایگزین بررسی مقررات جاری نیست.",
        ).pack(anchor="e", pady=(4, 10))
        self.calculator_pages = self._build_section_switcher(
            tab,
            (
                ("vat", "ارزش افزوده"),
                ("rates", "نرخ ارز مرجع"),
                ("payroll", "حقوق ۱۴۰۵"),
                ("settings", "تنظیمات مالیاتی"),
                ("depreciation", "استهلاک"),
                ("break_even", "نقطه سربه‌سر"),
            ),
        )
        self._build_vat_calculator(self.calculator_pages["vat"])
        self._build_reference_rates_page(self.calculator_pages["rates"])
        self._build_payroll_calculator(self.calculator_pages["payroll"])
        self._build_tax_settings_page(self.calculator_pages["settings"])
        self._build_depreciation_calculator(self.calculator_pages["depreciation"])
        self._build_break_even_calculator(self.calculator_pages["break_even"])

    def _build_reference_rates_page(self, page):
        page.configure(padding=18)
        ttk.Label(
            page,
            text="نرخ‌های مرجع ارز",
            style="SubTitle.TLabel",
        ).pack(anchor="e", pady=(0, 4))
        ttk.Label(
            page,
            text=(
                "با درخواست شما از بانک مرکزی اروپا دریافت می‌شود. نرخ هر ارز به ازای یک یورو است؛ "
                "صرفاً مرجع اطلاعاتی است و خودکار وارد فاکتور یا سند نمی‌شود. نرخ ریال ایران در این منبع نیست."
            ),
            justify="right",
            wraplength=600,
        ).pack(anchor="e", pady=(0, 10))
        self.reference_rates_status_var = tk.StringVar(
            value="برای دریافت آخرین نرخ مرجع، دکمهٔ زیر را بزنید."
        )
        self.reference_rates_button = ttk.Button(
            page,
            text="دریافت نرخ‌های مرجع آنلاین",
            style="Primary.TButton",
            command=self.check_reference_rates_online,
        )
        self.reference_rates_button.pack(fill="x", pady=(0, 8))
        ttk.Label(
            page,
            textvariable=self.reference_rates_status_var,
            style="Muted.TLabel",
            justify="right",
            wraplength=600,
        ).pack(anchor="e", pady=(0, 8))
        self.reference_rates_tree = self._make_tree(
            page,
            (
                ("currency", "ارز", 150),
                ("rate", "واحد ارز به ازای ۱ یورو", 260),
            ),
            height=16,
        )

    def check_reference_rates_online(self):
        self._start_online_request(
            "ecb-rates",
            (self.reference_rates_button, self.online_rates_button),
            self.reference_rates_status_var,
            "در حال دریافت نرخ روز از بانک مرکزی اروپا...",
            fetch_reference_rates,
            self._show_reference_rates,
            "دریافت نرخ‌های مرجع",
            (ECB_RATES_URL,),
        )

    def _show_reference_rates(self, rates: ReferenceRates):
        if hasattr(self, "reference_rates_button"):
            self.reference_rates_button.configure(state="normal")
        if hasattr(self, "online_rates_button"):
            self.online_rates_button.configure(state="normal")
        if rates.error:
            previous_date = getattr(self, "reference_rates_last_success_date", None)
            previous_status = (
                f" آخرین دریافت موفق: {previous_date}."
                if previous_date
                else ""
            )
            self.reference_rates_status_var.set(
                f"دریافت ناموفق بود؛ نرخ‌های قبلی نگه داشته شدند.{previous_status} "
                f"{rates.error}"
            )
            checked_at = datetime.now().astimezone().strftime("%Y/%m/%d %H:%M")
            self._set_online_source_status(
                (ECB_RATES_URL,), "دریافت ناموفق", checked_at
            )
            if hasattr(self, "online_sources_status_var"):
                self.online_sources_status_var.set(
                    f"دریافت نرخ ارز انجام نشد؛ نرخ‌های قبلی حفظ شدند. {rates.error}"
                )
            return
        self.reference_rates_tree.delete(
            *self.reference_rates_tree.get_children()
        )
        for currency, rate in sorted(rates.rates.items()):
            self.reference_rates_tree.insert(
                "",
                "end",
                values=(currency, format(rate, "f")),
            )
        self.reference_rates_status_var.set(
            f"تاریخ مرجع: {rates.rate_date} | پایه: {rates.base_currency} | "
            f"منبع: بانک مرکزی اروپا (ECB) | نرخ‌ها برای معامله نیستند."
        )
        self.reference_rates_last_success_date = rates.rate_date
        checked_at = datetime.now().astimezone().strftime("%Y/%m/%d %H:%M")
        self._set_online_source_status(
            (ECB_RATES_URL,), f"نرخ {rates.rate_date} دریافت شد", checked_at
        )
        if hasattr(self, "online_sources_status_var"):
            self.online_sources_status_var.set(
                f"نرخ‌های مرجع ECB به‌روز شد؛ تاریخ دادهٔ منبع {rates.rate_date} است."
            )

    def _calculator_page(self, page: ttk.Frame, title: str, fields: list[tuple[str, str]], calculate):
        page.configure(padding=18)
        ttk.Label(page, text=title, style="SubTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="e", padx=8, pady=(0, 8)
        )
        variables = {}
        for row_index, (key, label) in enumerate(fields, start=1):
            ttk.Label(page, text=label).grid(row=row_index, column=1, sticky="e", padx=8, pady=7)
            variable = tk.StringVar()
            self._amount_entry(
                page, textvariable=variable, justify="right", width=28
            ).grid(
                row=row_index, column=0, sticky="ew", padx=8, pady=7
            )
            variables[key] = variable
        result = ttk.Label(page, text="", style="SubTitle.TLabel", justify="right")
        result.grid(row=len(fields) + 2, column=0, columnspan=2, sticky="e", padx=8, pady=12)
        ttk.Button(
            page,
            text="محاسبه",
            style="Primary.TButton",
            command=lambda: self._run_calculation(lambda: calculate(variables), result),
        ).grid(row=len(fields) + 1, column=0, sticky="ew", padx=8, pady=8)
        page.columnconfigure(0, weight=1)
        return variables

    def _build_vat_calculator(self, notebook):
        fields = self._calculator_page(
            notebook,
            "ارزش افزوده",
            [("base", "مبلغ پایه (ریال)"), ("rate", "نرخ درصد")],
            lambda fields: (
                lambda result: f"مالیات: {rial(result['tax'])}    مبلغ با مالیات: {rial(result['total'])}"
            )(
                vat_calculation(
                    parse_amount(fields["base"].get(), "مبلغ پایه"),
                    parse_rate(fields["rate"].get(), "نرخ"),
                )
            ),
        )
        fields["rate"].set(self._setting_value("vat_rate_percent", "10"))
        self.vat_rate_var = fields["rate"]

    def _build_payroll_calculator(self, notebook):
        fields = self._calculator_page(
            notebook,
            "برآورد حقوق ماهانه بر اساس پلکان‌های ۱۴۰۵",
            [
                ("gross", "حقوق ناخالص (ریال)"),
                ("employee_rate", "بیمه سهم کارمند (%)"),
                ("other", "سایر کسورات (ریال)"),
                ("employer_rate", "بیمه سهم کارفرما (%)"),
            ],
            self._calculate_payroll,
        )
        fields["employee_rate"].set(self._setting_value("employee_insurance_percent", "7"))
        fields["employer_rate"].set(self._setting_value("employer_insurance_percent", "20"))
        self.payroll_employee_rate_var = fields["employee_rate"]
        self.payroll_employer_rate_var = fields["employer_rate"]

    def _calculate_payroll(self, fields):
        result = payroll_calculation_1405(
            parse_amount(fields["gross"].get(), "حقوق ناخالص"),
            parse_rate(fields["employee_rate"].get(), "درصد بیمه کارمند"),
            parse_rate(fields["employer_rate"].get(), "درصد بیمه کارفرما"),
            self._income_tax_brackets(),
            parse_amount(fields["other"].get() or "0", "سایر کسورات"),
        )
        return (
            f"خالص پرداختی: {rial(result['net_pay'])}    "
            f"مالیات برآوردی: {rial(result['income_tax'])}    "
            f"هزینه کارفرما: {rial(result['employer_cost'])}"
        )

    def _setting_value(self, key, fallback=""):
        setting = self.book.tax_settings().get(key)
        return setting["setting_value"] if setting else fallback

    def _income_tax_brackets(self):
        try:
            raw_brackets = json.loads(self._setting_value("income_tax_brackets", "[]"))
            return [(limit, Decimal(str(rate))) for limit, rate in raw_brackets]
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError(
                "تنظیم پلکان‌های مالیاتی معتبر نیست؛ آن را در تنظیمات اصلاح کنید."
            ) from error

    def _build_tax_settings_page(self, page):
        page.configure(padding=18)
        ttk.Label(
            page,
            text="مقادیر پیش‌فرض قابل ویرایش؛ مبلغ‌ها به ریال و بازه‌ها ماهانه هستند",
            style="SubTitle.TLabel",
        ).pack(anchor="e")
        form = ttk.Frame(page, style="Card.TFrame", padding=12)
        form.pack(fill="x", pady=8)
        settings = self.book.tax_settings()
        brackets = json.loads(settings["income_tax_brackets"]["setting_value"])
        fields = [
            ("vat", "نرخ پایه ارزش افزوده (%)", settings["vat_rate_percent"]["setting_value"]),
            ("employee", "بیمه سهم کارمند (%)", settings["employee_insurance_percent"]["setting_value"]),
            ("employer", "بیمه سهم کارفرما (%)", settings["employer_insurance_percent"]["setting_value"]),
            ("exemption", "معافیت ماهانه مالیات حقوق", str(brackets[0][0])),
        ]
        fields.extend(
            (f"limit_{index}", f"سقف پلکان {index} مالیات حقوق (ریال)", str(limit))
            for index, (limit, _) in enumerate(brackets[1:-1], start=1)
        )
        fields.extend(
            (f"rate_{index}", f"نرخ پلکان {index} به بعد (%)", str(rate))
            for index, (_, rate) in enumerate(brackets[1:], start=1)
        )
        self.tax_settings_fields = {}
        self.tax_settings_field_widgets = []
        for index, (key, label, initial) in enumerate(fields):
            variable = tk.StringVar(value=format_numeric_input(initial)[0])
            label_widget = ttk.Label(form, text=label, style="Card.TLabel")
            entry = self._amount_entry(
                form, textvariable=variable, justify="right", width=28
            )
            self.tax_settings_fields[key] = (variable, entry)
            self.tax_settings_field_widgets.append((label_widget, entry))

        metadata = ttk.Frame(form, style="CardContent.TFrame")
        self.tax_settings_metadata = metadata
        self.tax_settings_metadata_widgets = []
        defaults = (
            ("effective_from", "تاریخ اثر", settings["income_tax_brackets"]["effective_from"]),
            ("source_name", "نام مأخذ (برای تغییر منبع همه)", settings["income_tax_brackets"]["source_name"]),
            ("source_url", "نشانی مأخذ (برای تغییر منبع همه)", settings["income_tax_brackets"]["source_url"]),
        )
        for row, (key, label, initial) in enumerate(defaults):
            variable = tk.StringVar(value=initial)
            label_widget = ttk.Label(metadata, text=label, style="Card.TLabel")
            entry = ttk.Entry(metadata, textvariable=variable, justify="right")
            self.tax_settings_fields[key] = (variable, entry)
            self.tax_settings_metadata_widgets.append((label_widget, entry))
        self._layout_tax_settings_fields(False)
        ttk.Button(
            page, text="ذخیره تنظیمات ۱۴۰۵", style="Primary.TButton",
            command=self.save_tax_settings,
        ).pack(fill="x", pady=8)
        self.tax_source_status_var = tk.StringVar(
            value="منابع آنلاین فقط با درخواست شما بررسی می‌شوند؛ هیچ رقمی خودکار تغییر نمی‌کند."
        )
        self.tax_source_check_button = ttk.Button(
            page,
            text="بررسی آنلاین منابع رسمی",
            command=self.check_tax_sources_online,
        )
        self.tax_source_check_button.pack(fill="x", pady=(0, 4))
        ttk.Label(
            page,
            textvariable=self.tax_source_status_var,
            justify="right",
            wraplength=800,
        ).pack(anchor="e", pady=(0, 6))
        ttk.Label(
            page,
            text=(
                "منبع و تاریخ اثر همراه مقادیر ذخیره می‌شوند. بیمه و شمول مالیات به نوع قرارداد "
                "و اقلام حقوق وابسته است؛ خروجی محاسبه برآوردی است. متن منبع برای بررسی دستی "
                "نمایش داده می‌شود و به دلیل نبود قالب ساختاریافتهٔ پایدار، نرخ از آن استخراج نمی‌شود."
            ),
            justify="right", wraplength=800,
        ).pack(anchor="e", pady=6)

    def check_tax_sources_online(self):
        settings = self.book.tax_settings()
        sources = [
            (setting["source_name"], setting["source_url"])
            for setting in settings.values()
        ]
        source_urls = tuple(sorted({url for _, url in sources if url}))
        self._start_online_request(
            "tax-sources",
            (self.tax_source_check_button, self.online_tax_sources_button),
            self.tax_source_status_var,
            "در حال دریافت منابع؛ ممکن است چند لحظه طول بکشد...",
            lambda: (
                fetch_tax_sources(sources),
                datetime.now().astimezone().strftime("%Y/%m/%d %H:%M"),
            ),
            lambda result: self._show_tax_source_results(*result),
            "بررسی منابع مالیاتی",
            source_urls,
        )

    def _show_tax_source_results(self, documents, checked_at):
        if hasattr(self, "tax_source_check_button"):
            self.tax_source_check_button.configure(state="normal")
        if hasattr(self, "online_tax_sources_button"):
            self.online_tax_sources_button.configure(state="normal")
        successful = sum(not document.error for document in documents)
        self.tax_source_status_var.set(
            f"آخرین بررسی: {checked_at} | دریافت موفق: {successful} از {len(documents)} منبع"
        )
        if hasattr(self, "online_sources_status_var"):
            self.online_sources_status_var.set(
                f"بررسی منابع مالیاتی تمام شد: {successful} از {len(documents)} منبع متن دریافت کردند."
            )
        for document in documents:
            self._set_online_source_status(
                (document.source_url,),
                "دریافت ناموفق" if document.error else "متن دریافت شد",
                checked_at,
            )
        window = self._create_internal_window(
            "بررسی منابع مالیاتی",
            preferred_size=(760, 560),
            minimum_size=(420, 320),
        )
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        notice = ttk.Label(
            window,
            text=(
                f"زمان بررسی: {checked_at}  •  مقادیر ذخیره‌شده تغییر نکرده‌اند. "
                "متن زیر را با سند رسمی تطبیق دهید و در صورت نیاز ارقام را دستی وارد کنید."
            ),
            justify="right",
        )
        notice.grid(row=0, column=0, sticky="ew", padx=12, pady=10)

        def resize_notice(event):
            if event.widget is window:
                notice.configure(wraplength=max(220, event.width - 32))

        window.bind("<Configure>", resize_notice, add="+")
        content = ttk.Frame(window)
        content.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 10))
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)
        text = tk.Text(content, wrap="word", height=20, state="normal")
        scrollbar = ttk.Scrollbar(content, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        for document in documents:
            text.insert("end", f"{document.source_name}\n{document.source_url}\n")
            if document.error:
                text.insert("end", f"خطا: {document.error}\n")
            else:
                if document.final_url != document.source_url:
                    text.insert("end", f"نشانی نهایی: {document.final_url}\n")
                text.insert("end", f"{document.text}\n")
            text.insert("end", "\n" + ("-" * 72) + "\n\n")
        text.configure(state="disabled")
        ttk.Button(window, text="بستن", command=window.destroy).grid(
            row=2, column=0, sticky="ew", padx=12, pady=(0, 12)
        )

    def _layout_tax_settings_fields(self, compact):
        form = self.tax_settings_field_widgets[0][0].master
        for column in range(2):
            form.columnconfigure(column, weight=0)
            self.tax_settings_metadata.columnconfigure(column, weight=0)
        if compact:
            for index, (label, entry) in enumerate(self.tax_settings_field_widgets):
                label.grid(row=index * 2, column=1, sticky="e", padx=8, pady=(5, 0))
                entry.grid(
                    row=index * 2 + 1, column=0, columnspan=2,
                    sticky="ew", padx=8, pady=(0, 5),
                )
            metadata_row = len(self.tax_settings_field_widgets) * 2 + 1
            for index, (label, entry) in enumerate(self.tax_settings_metadata_widgets):
                label.grid(row=index * 2, column=1, sticky="e", padx=8, pady=(5, 0))
                entry.grid(
                    row=index * 2 + 1, column=0, columnspan=2,
                    sticky="ew", padx=8, pady=(0, 5),
                )
        else:
            for index, (label, entry) in enumerate(self.tax_settings_field_widgets):
                row = index // 2
                label.grid(row=row, column=1, sticky="e", padx=8, pady=5)
                entry.grid(row=row, column=0, sticky="ew", padx=8, pady=5)
            metadata_row = (len(self.tax_settings_field_widgets) + 1) // 2
            for index, (label, entry) in enumerate(self.tax_settings_metadata_widgets):
                label.grid(row=index, column=1, sticky="e", padx=8, pady=5)
                entry.grid(row=index, column=0, sticky="ew", padx=8, pady=5)
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1 if not compact else 0)
        self.tax_settings_metadata.grid(
            row=metadata_row, column=0, columnspan=2, sticky="ew", pady=(8, 0)
        )
        self.tax_settings_metadata.columnconfigure(0, weight=1)
        self.tax_settings_metadata.columnconfigure(1, weight=1 if not compact else 0)

    def save_tax_settings(self):
        get_value = lambda key: self.tax_settings_fields[key][0].get().strip()
        try:
            vat_rate = parse_rate(get_value("vat"), "نرخ ارزش افزوده")
            employee_rate = parse_rate(get_value("employee"), "بیمه سهم کارمند")
            employer_rate = parse_rate(get_value("employer"), "بیمه سهم کارفرما")
            exemption = parse_amount(get_value("exemption"), "معافیت مالیاتی")
            limits = [
                parse_amount(get_value(f"limit_{index}"), f"سقف پلکان {index}")
                for index in range(1, 5)
            ]
            rates = [
                parse_rate(get_value(f"rate_{index}"), f"نرخ پلکان {index}")
                for index in range(1, 6)
            ]
            if limits != sorted(set(limits)) or any(limit <= exemption for limit in limits):
                raise ValueError("سقف‌های پلکان باید مثبت، صعودی و بیشتر از معافیت باشند.")
            if any(rate > 100 for rate in rates):
                raise ValueError("نرخ پلکان نمی‌تواند بیشتر از ۱۰۰ درصد باشد.")
            effective_from = get_value("effective_from")
            source_name = get_value("source_name")
            source_url = get_value("source_url")
            if not source_name or not source_url:
                raise ValueError("نام و نشانی مأخذ را وارد کنید.")
            brackets = [[exemption, 0]]
            brackets.extend(
                [limit, str(rate)] for limit, rate in zip(limits, rates[:4])
            )
            brackets.append([None, str(rates[4])])
            changes = {
                "vat_rate_percent": str(vat_rate),
                "employee_insurance_percent": str(employee_rate),
                "employer_insurance_percent": str(employer_rate),
                "income_tax_brackets": json.dumps(brackets, separators=(",", ":")),
            }
            existing_settings = self.book.tax_settings()
            default_source = existing_settings["income_tax_brackets"]
            if (
                source_name == default_source["source_name"]
                and source_url == default_source["source_url"]
            ):
                source_by_key = {
                    key: (existing_settings[key]["source_name"], existing_settings[key]["source_url"])
                    for key in changes
                }
            else:
                source_by_key = None
            preview = self._tax_settings_change_preview(existing_settings, changes)
            confirmation = (
                f"سال مالیاتی: ۱۴۰۵\nتاریخ اثر: {effective_from}\n"
                f"مأخذ: {source_name}\n{source_url}\n\n"
                f"تغییرات:\n{preview}\n\n"
                "آیا این مقادیر را با منبع بررسی کرده‌اید و تأیید می‌کنید؟"
            )
            if not messagebox.askyesno(
                "بازبینی و تأیید تنظیمات مالیاتی",
                confirmation,
                parent=self.root,
            ):
                return
            self.book.update_tax_settings(
                changes, "1405", effective_from, source_name, source_url,
                source_by_key,
            )
        except (ValueError, AccountingError) as error:
            messagebox.showerror("تنظیمات مالیاتی", str(error), parent=self.root)
            return
        self.vat_rate_var.set(str(vat_rate))
        self.payroll_employee_rate_var.set(str(employee_rate))
        self.payroll_employer_rate_var.set(str(employer_rate))
        self._update_invoice_total()
        self._refresh_online_sources()
        messagebox.showinfo(
            "تنظیمات مالیاتی",
            "تنظیمات همراه با منبع و تاریخ اثر ذخیره شد.",
            parent=self.root,
        )

    def _tax_settings_change_preview(self, current, proposed):
        labels = {
            "vat_rate_percent": "نرخ پایهٔ ارزش افزوده",
            "employee_insurance_percent": "بیمهٔ سهم کارمند",
            "employer_insurance_percent": "بیمهٔ سهم کارفرما",
            "income_tax_brackets": "پلکان‌های مالیات حقوق ماهانه",
        }

        def display(key, value):
            if key != "income_tax_brackets":
                return f"{value}%"
            brackets = json.loads(value)
            exemption = brackets[0][0]
            tiers = [
                f"{'بدون سقف' if limit is None else rial(limit)} با نرخ {rate}%"
                for limit, rate in brackets[1:]
            ]
            return f"معافیت {rial(exemption)}؛ " + "، ".join(tiers)

        lines = []
        for key, new_value in proposed.items():
            old_value = current[key]["setting_value"]
            if old_value != new_value:
                lines.append(
                    f"• {labels[key]} | قبل: {display(key, old_value)}"
                    f" | بعد: {display(key, new_value)}"
                )
        return "\n".join(lines) if lines else "مقادیر بدون تغییر؛ فقط تاریخ اثر یا مأخذ به‌روزرسانی می‌شود."

    def _build_depreciation_calculator(self, notebook):
        self._calculator_page(
            notebook,
            "استهلاک خط مستقیم",
            [
                ("cost", "بهای تمام‌شده (ریال)"),
                ("salvage", "ارزش اسقاط (ریال)"),
                ("months", "عمر مفید (ماه)"),
            ],
            self._calculate_depreciation,
        )

    def _calculate_depreciation(self, fields):
        monthly = straight_line_depreciation(
            parse_amount(fields["cost"].get(), "بهای تمام‌شده"),
            parse_amount(fields["salvage"].get(), "ارزش اسقاط"),
            parse_amount(fields["months"].get(), "عمر مفید"),
        )
        return f"استهلاک ماهانه: {rial(monthly)}"

    def _build_break_even_calculator(self, notebook):
        self._calculator_page(
            notebook,
            "نقطه سربه‌سر",
            [
                ("fixed", "هزینه ثابت (ریال)"),
                ("price", "قیمت فروش هر واحد (ریال)"),
                ("variable", "هزینه متغیر هر واحد (ریال)"),
            ],
            self._calculate_break_even,
        )

    def _calculate_break_even(self, fields):
        units = break_even_units(
            parse_amount(fields["fixed"].get(), "هزینه ثابت"),
            parse_amount(fields["price"].get(), "قیمت فروش"),
            parse_amount(fields["variable"].get(), "هزینه متغیر"),
        )
        return f"تعداد واحد برای سربه‌سر: {units}"

    def _run_calculation(self, operation, result_label):
        try:
            result_label.configure(text=operation())
        except ValueError as error:
            messagebox.showerror("ورودی نامعتبر", str(error), parent=self.root)

    def _make_tree(self, parent, columns, height=14):
        column_keys = tuple(column[0] for column in columns)
        tree = ttk.Treeview(
            parent,
            columns=column_keys,
            displaycolumns=tuple(reversed(column_keys)),
            show="headings",
            height=height,
        )
        for key, heading, width in columns:
            tree.heading(key, text=heading, anchor="e")
            tree.column(key, width=width, minwidth=60, anchor="e", stretch=True)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        horizontal_scrollbar = ttk.Scrollbar(
            parent, orient="horizontal", command=tree.xview
        )

        def update_scrollbar(scrollbar_widget, first, last, side):
            scrollbar_widget.set(first, last)
            needs_scroll = scrollbar_needed(first, last)
            is_visible = scrollbar_widget.winfo_manager() == "pack"
            if needs_scroll and not is_visible:
                options = {"side": side}
                if side == "bottom":
                    options["fill"] = "x"
                else:
                    options["fill"] = "y"
                scrollbar_widget.pack(**options)
            elif not needs_scroll and is_visible:
                scrollbar_widget.pack_forget()

        tree.configure(
            yscrollcommand=lambda first, last: update_scrollbar(
                scrollbar, first, last, "left"
            ),
            xscrollcommand=lambda first, last: update_scrollbar(
                horizontal_scrollbar, first, last, "bottom"
            ),
        )
        tree.pack(side="right", fill="both", expand=True)
        return tree

    def _party_name(self, party_id):
        return self.party_names_by_id.get(party_id, "—") if party_id is not None else "—"

    def add_voucher_line(self):
        try:
            debit_label = self.debit_account_var.get()
            credit_label = self.credit_account_var.get()
            debit_code = self.accounts_by_label[debit_label]
            credit_code = self.accounts_by_label[credit_label]
            debit_party = self.parties_by_label.get(self.debit_party_var.get())
            credit_party = self.parties_by_label.get(self.credit_party_var.get())
            debit = parse_amount(self.debit_var.get() or "0", "بدهکار")
            credit = parse_amount(self.credit_var.get() or "0", "بستانکار")
            if debit <= 0 or credit <= 0:
                raise ValueError("مبلغ بدهکار و بستانکار باید بیشتر از صفر باشد.")
            if debit != credit:
                raise ValueError("مبلغ بدهکار و بستانکار این جفت باید برابر باشد.")
        except (KeyError, ValueError) as error:
            messagebox.showerror("ورودی نامعتبر", str(error), parent=self.root)
            return
        self.pending_lines.extend((
            VoucherLine(debit_code, debit, 0, debit_party),
            VoucherLine(credit_code, 0, credit, credit_party),
        ))
        self.lines_tree.insert(
            "",
            "end",
            values=(
                debit_label.split(" | ", 1)[1],
                self._party_name(debit_party),
                rial(debit),
                "—",
            ),
        )
        self.lines_tree.insert(
            "",
            "end",
            values=(
                credit_label.split(" | ", 1)[1],
                self._party_name(credit_party),
                "—",
                rial(credit),
            ),
        )
        self.debit_var.set("")
        self.credit_var.set("")
        self.pair_status_label.configure(
            text=f"جفت ثبت شد: {rial(debit)} بدهکار و بستانکار",
            foreground=UI_COLORS["positive"],
        )
        self._update_voucher_totals()

    def remove_voucher_line(self):
        selection = self.lines_tree.selection()
        if not selection:
            return
        pair_indices = sorted(
            {self.lines_tree.index(item) // 2 for item in selection},
            reverse=True,
        )
        children = self.lines_tree.get_children()
        for pair_index in pair_indices:
            row_index = pair_index * 2
            self.lines_tree.delete(children[row_index + 1])
            self.lines_tree.delete(children[row_index])
            del self.pending_lines[row_index:row_index + 2]
        self._update_voucher_totals()

    def _update_voucher_totals(self):
        debit = sum(line.debit for line in self.pending_lines)
        credit = sum(line.credit for line in self.pending_lines)
        self.voucher_total_label.configure(
            text=f"جمع بدهکار: {rial(debit)}  |  جمع بستانکار: {rial(credit)}"
        )
        balanced = debit == credit and debit > 0
        self.voucher_total_label.configure(
            foreground=(
                UI_COLORS["positive"] if balanced else UI_COLORS["warning"]
            )
        )

    def save_voucher(self):
        try:
            self.book.create_voucher(
                self.date_var.get().strip(),
                self.description_var.get(),
                self.pending_lines,
            )
        except AccountingError as error:
            messagebox.showerror("ثبت سند انجام نشد", str(error), parent=self.root)
            return
        self.pending_lines.clear()
        self.lines_tree.delete(*self.lines_tree.get_children())
        self.date_var.set("1405/01/01")
        self.description_var.set("")
        self.debit_var.set("")
        self.credit_var.set("")
        self.debit_party_var.set("")
        self.credit_party_var.set("")
        self.pair_status_label.configure(
            text="مبالغ بدهکار و بستانکار باید برابر باشند.",
            foreground=UI_COLORS["text"],
        )
        self._update_voucher_totals()
        self.refresh_all()
        messagebox.showinfo("ثبت سند", "سند با موفقیت ثبت شد.", parent=self.root)

    def delete_selected_voucher(self):
        selection = self.vouchers_tree.selection()
        if len(selection) != 1:
            messagebox.showerror(
                "حذف سند", "یک سند را از فهرست انتخاب کنید.", parent=self.root
            )
            return
        voucher_id = int(selection[0])
        selected_values = self.vouchers_tree.item(selection[0], "values")
        if not messagebox.askyesno(
            "تأیید حذف سند",
            f"سند شمارهٔ {voucher_id} ({selected_values[2]}) حذف شود؟",
            parent=self.root,
        ):
            return
        try:
            self.book.delete_voucher(voucher_id)
        except AccountingError as error:
            messagebox.showerror("حذف سند", str(error), parent=self.root)
            return
        self.refresh_all()
        messagebox.showinfo("حذف سند", "سند با موفقیت حذف شد.", parent=self.root)

    def refresh_all(self):
        accounts = self.book.accounts()
        self.accounts_by_label = {
            f"{account['code']} | {account['name']}": account["code"]
            for account in accounts
        }
        account_labels = list(self.accounts_by_label)
        self.debit_account_combo["values"] = account_labels
        self.credit_account_combo["values"] = account_labels
        bank_accounts = [
            account for account in accounts
            if account["category"] == "asset"
            and (account["code"].startswith("1002") or "بانک" in account["name"])
        ]
        self.bank_account_by_label = {
            f"{account['code']} | {account['name']}": account["code"]
            for account in bank_accounts
        }
        bank_account_labels = list(self.bank_account_by_label)
        self.bank_account_combo["values"] = bank_account_labels
        if self.bank_account_var.get() not in bank_account_labels:
            default_bank_account = next(
                (
                    label for label in bank_account_labels
                    if self.bank_account_by_label[label] == "1002"
                ),
                bank_account_labels[0] if bank_account_labels else "",
            )
            self.bank_account_var.set(default_bank_account)
        if hasattr(self, "check_bank_account_combo"):
            self.check_bank_account_by_label = dict(self.bank_account_by_label)
            self.check_bank_account_combo["values"] = bank_account_labels
            if self.check_bank_account_var.get() not in bank_account_labels:
                self.check_bank_account_var.set(
                    bank_account_labels[0] if bank_account_labels else ""
                )
        settlement_accounts = [
            account for account in accounts
            if account["category"] == "asset"
            and (
                account["code"].startswith(("1001", "1002", "1003"))
                or any(
                    keyword in account["name"]
                    for keyword in ("صندوق", "بانک", "تنخواه")
                )
            )
        ]
        self.invoice_payment_accounts_by_label = {
            f"{account['code']} | {account['name']}": account["code"]
            for account in settlement_accounts
        }
        self.invoice_return_payment_accounts_by_label = dict(
            self.invoice_payment_accounts_by_label
        )
        settlement_labels = list(self.invoice_payment_accounts_by_label)
        self.invoice_payment_account_combo["values"] = settlement_labels
        self.invoice_return_payment_account_combo["values"] = settlement_labels
        default_settlement = next(
            (
                label for label in settlement_labels
                if self.invoice_payment_accounts_by_label[label] == "1002"
            ),
            settlement_labels[0] if settlement_labels else "",
        )
        if self.invoice_payment_account_var.get() not in settlement_labels:
            self.invoice_payment_account_var.set(default_settlement)
        if self.invoice_return_payment_account_var.get() not in settlement_labels:
            self.invoice_return_payment_account_var.set(default_settlement)
        if account_labels and not self.debit_account_var.get():
            self.debit_account_var.set(account_labels[0])
        if account_labels and not self.credit_account_var.get():
            default_credit = next(
                (label for label in account_labels if label.startswith("4001 | ")),
                account_labels[0],
            )
            self.credit_account_var.set(default_credit)
        self.accounts_tree.delete(*self.accounts_tree.get_children())
        category_names = {
            "asset": "دارایی",
            "liability": "بدهی",
            "equity": "حقوق مالکانه",
            "revenue": "درآمد",
            "expense": "هزینه",
        }
        side_names = {"debit": "بدهکار", "credit": "بستانکار"}
        for account in accounts:
            self.accounts_tree.insert(
                "",
                "end",
                values=(
                    account["code"],
                    account["name"],
                    category_names[account["category"]],
                    side_names[account["normal_side"]],
                ),
            )

        parties = self.book.parties()
        self.parties_by_label = {
            f"{party['id']} | {party['name']} ({'مشتری' if party['party_type'] == 'customer' else 'فروشنده'})": party["id"]
            for party in parties
        }
        direction = getattr(self, "check_direction_var", None)
        if direction is not None:
            direction_label = direction.get()
            party_type = "مشتری" if direction_label == "دریافتی" else "فروشنده"
            self.check_parties_by_label = {
                f"{party['id']} | {party['name']}": party["id"]
                for party in parties
                if party["party_type"] == ("customer" if party_type == "مشتری" else "supplier")
            }
            check_party_choices = list(self.check_parties_by_label)
            self.check_party_combo["values"] = check_party_choices
            if self.check_party_var.get() not in check_party_choices:
                self.check_party_var.set(
                    check_party_choices[0] if check_party_choices else ""
                )
        party_choices = ["بدون طرف حساب", *self.parties_by_label]
        self.debit_party_combo["values"] = party_choices
        self.credit_party_combo["values"] = party_choices
        if self.debit_party_var.get() not in party_choices:
            self.debit_party_var.set(party_choices[0])
        if self.credit_party_var.get() not in party_choices:
            self.credit_party_var.set(party_choices[0])
        self.party_names_by_id = {party["id"]: party["name"] for party in parties}
        self.account_ledger_combo["values"] = account_labels
        if self.account_ledger_var.get() not in account_labels:
            default_ledger_account = next(
                (label for label in account_labels if label.startswith("1001 | ")),
                account_labels[0] if account_labels else "",
            )
            self.account_ledger_var.set(default_ledger_account)
        party_ledger_choices = list(self.parties_by_label)
        self.party_ledger_combo["values"] = party_ledger_choices
        if self.party_ledger_var.get() not in party_ledger_choices:
            self.party_ledger_var.set(
                party_ledger_choices[0] if party_ledger_choices else ""
            )
        self.parties_tree.delete(*self.parties_tree.get_children())
        for party in parties:
            self.parties_tree.insert(
                "",
                "end",
                values=(
                    "مشتری" if party["party_type"] == "customer" else "فروشنده",
                    party["name"],
                    party["national_code"] or "—",
                    party["phone"] or "—",
                ),
            )
        products = self.book.products()
        selected_method = self.book.inventory_cost_method()
        selected_method_label = next(
            label
            for label, method in self.inventory_method_labels.items()
            if method == selected_method
        )
        self.inventory_method_var.set(selected_method_label)
        self.products_by_label = {
            f"{product['code']} | {product['name']}": product["id"]
            for product in products
        }
        self.products_by_id = {product["id"]: product for product in products}
        self.stock_products_by_label = {
            label: product_id
            for label, product_id in self.products_by_label.items()
            if self.products_by_id[product_id]["item_type"] == "goods"
        }
        stock_product_labels = list(self.stock_products_by_label)
        self.adjust_product_combo["values"] = stock_product_labels
        if self.adjust_product_var.get() not in stock_product_labels:
            self.adjust_product_var.set(
                stock_product_labels[0] if stock_product_labels else ""
            )
        self.products_tree.delete(*self.products_tree.get_children())
        for product in products:
            self.products_tree.insert(
                "",
                "end",
                values=(
                    product["code"],
                    product["name"],
                    "خدمت" if product["item_type"] == "service" else "کالا",
                    product["unit"],
                    rial(product["purchase_price"]),
                    rial(product["sale_price"]),
                    f"{product['stock']:,.0f} {product['unit']}",
                    rial(product["average_cost"]),
                    rial(product["inventory_value"]),
                ),
            )

        self._update_invoice_product_choices()
        self._update_invoice_party_choices()
        self._suggest_invoice_price()

        self.invoices_tree.delete(*self.invoices_tree.get_children())
        for invoice in self.book.invoices():
            self.invoices_tree.insert(
                "",
                "end",
                iid=str(invoice["id"]),
                values=(
                    invoice["id"],
                    "فروش" if invoice["invoice_type"] == "sale" else "خرید",
                    invoice["date"],
                    invoice["party_name"],
                    rial(invoice["subtotal"]),
                    rial(invoice["discount_amount"]),
                    rial(invoice["vat_amount"]),
                    rial(invoice["total"]),
                    rial(invoice["paid"]),
                    rial(invoice["remaining"]),
                    "نهایی" if invoice["status"] == "posted" else "پیش‌نویس",
                ),
            )
        self.invoice_returns_tree.delete(
            *self.invoice_returns_tree.get_children()
        )
        for returned in self.book.invoice_returns():
            self.invoice_returns_tree.insert(
                "",
                "end",
                iid=str(returned["id"]),
                values=(
                    returned["id"],
                    returned["invoice_id"],
                    "فروش" if returned["invoice_type"] == "sale" else "خرید",
                    returned["date"],
                    returned["party_name"],
                    rial(returned["total"]),
                    rial(returned["paid"]),
                    rial(returned["remaining"]),
                    "نهایی" if returned["status"] == "posted" else "پیش‌نویس",
                ),
            )
        self._update_invoice_payment_status()
        self._update_invoice_return_payment_status()

        self.vouchers_tree.delete(*self.vouchers_tree.get_children())
        vouchers = self.book.vouchers()
        for voucher in vouchers:
            self.vouchers_tree.insert(
                "",
                "end",
                iid=str(voucher["id"]),
                values=(
                    voucher["id"],
                    voucher["date"],
                    voucher["description"],
                    rial(voucher["total"]),
                ),
            )

        trial_balance = self.book.trial_balance()
        self.trial_tree.delete(*self.trial_tree.get_children())
        for row in trial_balance:
            if row["debit"] or row["credit"]:
                self.trial_tree.insert(
                    "",
                    "end",
                    values=(
                        row["code"],
                        row["name"],
                        rial(row["debit"]) if row["debit"] else "—",
                        rial(row["credit"]) if row["credit"] else "—",
                    ),
                )
        summary = self.book.financial_summary()
        for key, label in self.dashboard_cards.items():
            label.configure(text=rial(summary[key]))
        for key, label in self.statement_values.items():
            label.configure(text=rial(summary[key]))
        self.fiscal_period_tree.delete(
            *self.fiscal_period_tree.get_children()
        )
        for period in self.book.fiscal_periods():
            self.fiscal_period_tree.insert(
                "",
                "end",
                iid=str(period["id"]),
                values=(
                    period["id"],
                    period["name"],
                    period["start_date"],
                    period["end_date"],
                    "بسته" if period["status"] == "closed" else "باز",
                    period["closing_voucher_id"] or "—",
                ),
            )
        previous_reconciliation = self.bank_reconciliation_var.get()
        reconciliations = self.book.bank_reconciliations()
        self.bank_reconciliation_by_label = {
            (
                f"{item['id']} | {item['account_code']} {item['account_name']} | "
                f"{item['statement_date']} | "
                f"{'نهایی‌شده' if item['status'] == 'completed' else 'باز'}"
            ): item["id"]
            for item in reconciliations
        }
        reconciliation_labels = list(self.bank_reconciliation_by_label)
        self.bank_reconciliation_combo["values"] = reconciliation_labels
        if previous_reconciliation not in reconciliation_labels:
            self.bank_reconciliation_var.set(
                reconciliation_labels[0] if reconciliation_labels else ""
            )
        self._refresh_bank_reconciliation()
        self._refresh_checks()
        self._refresh_online_sources()


def main():
    book = AccountingBook(database_path())
    root = tk.Tk()
    HesabinoApp(root, book)
    root.mainloop()


if __name__ == "__main__":
    main()

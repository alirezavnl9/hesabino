"""Manual retrieval of public ECB reference rates for display only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from xml.etree import ElementTree
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


ECB_RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
MAX_XML_BYTES = 256 * 1024
ALLOWED_ECB_HOST = "www.ecb.europa.eu"


@dataclass(frozen=True)
class ReferenceRates:
    rate_date: str
    base_currency: str
    rates: dict[str, Decimal]
    source_url: str
    error: str = ""


def _validate_ecb_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != ALLOWED_ECB_HOST:
        raise ValueError("نشانی نرخ باید به منبع رسمی HTTPS بانک مرکزی اروپا محدود باشد.")


def _parse_rates(xml_data: bytes) -> tuple[str, dict[str, Decimal]]:
    if b"<!DOCTYPE" in xml_data.upper() or b"<!ENTITY" in xml_data.upper():
        raise ValueError("سند نرخ شامل تعریف موجودیت XML غیرمجاز است.")
    try:
        root = ElementTree.fromstring(xml_data)
    except ElementTree.ParseError as error:
        raise ValueError("ساختار سند نرخ معتبر نیست.") from error

    rate_date = None
    rates = {}
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] == "Cube":
            if element.get("time"):
                rate_date = element.get("time")
            currency = element.get("currency")
            raw_rate = element.get("rate")
            if currency and raw_rate:
                try:
                    rate = Decimal(raw_rate)
                except InvalidOperation as error:
                    raise ValueError(f"نرخ {currency} معتبر نیست.") from error
                if not rate.is_finite() or rate <= 0 or currency in rates:
                    raise ValueError(f"نرخ {currency} نامعتبر یا تکراری است.")
                rates[currency] = rate
    if rate_date is None:
        raise ValueError("تاریخ مرجع در سند نرخ پیدا نشد.")
    try:
        date.fromisoformat(rate_date)
    except ValueError as error:
        raise ValueError("تاریخ مرجع در سند نرخ معتبر نیست.") from error
    if not rates:
        raise ValueError("هیچ نرخ ارزی معتبری در سند پیدا نشد.")
    return rate_date, rates


def fetch_reference_rates() -> ReferenceRates:
    """Fetch ECB reference rates; return source/network errors without fallback."""
    try:
        _validate_ecb_url(ECB_RATES_URL)
        request = Request(
            ECB_RATES_URL,
            headers={"User-Agent": "Hesabino/0.14.2 (ECB reference rates)"},
        )
        with urlopen(request, timeout=12) as response:
            final_url = response.geturl()
            _validate_ecb_url(final_url)
            xml_data = response.read(MAX_XML_BYTES + 1)
            if len(xml_data) > MAX_XML_BYTES:
                raise ValueError("حجم سند نرخ از حد مجاز بیشتر است.")
        rate_date, rates = _parse_rates(xml_data)
        return ReferenceRates(
            rate_date=rate_date,
            base_currency="EUR",
            rates=rates,
            source_url=final_url,
        )
    except HTTPError as error:
        message = f"پاسخ HTTP {error.code}"
    except URLError as error:
        message = f"خطای ارتباط: {error.reason}"
    except TimeoutError:
        message = "مهلت دریافت نرخ‌ها به پایان رسید."
    except HTTPException as error:
        message = f"پاسخ سرور نامعتبر است: {error}"
    except OSError as error:
        message = f"خطای دریافت نرخ‌ها: {error}"
    except ValueError as error:
        message = str(error)
    return ReferenceRates("", "EUR", {}, ECB_RATES_URL, message)

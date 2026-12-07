"""User-initiated retrieval of tax source documents for manual review."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_PREVIEW_CHARACTERS = 7000
ALLOWED_SOURCE_DOMAINS = ("intamedia.ir", "tamin.ir", "tehran.ir")


@dataclass(frozen=True)
class TaxSourceDocument:
    source_name: str
    source_url: str
    final_url: str
    text: str
    error: str = ""


class _VisibleTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_tags: list[str] = []

    def handle_starttag(self, tag, _attrs):
        if tag.lower() in ("script", "style", "noscript", "svg"):
            self._ignored_tags.append(tag.lower())

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._ignored_tags and self._ignored_tags[-1] == tag:
            self._ignored_tags.pop()

    def handle_data(self, data):
        if not self._ignored_tags and data.strip():
            self.parts.append(data.strip())


def _validate_source_url(url: str) -> None:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not any(
            hostname == domain or hostname.endswith("." + domain)
            for domain in ALLOWED_SOURCE_DOMAINS
        )
    ):
        raise ValueError("نشانی منبع باید HTTPS و متعلق به یکی از دامنه‌های رسمی باشد.")


def _decode_document(body: bytes, charset: str | None) -> str:
    if body.startswith(b"%PDF"):
        raise ValueError("منبع PDF است و متن آن در پیش‌نمایش قابل استخراج نیست.")
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _visible_text(document: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(document)
    return "\n".join(parser.parts)[:MAX_PREVIEW_CHARACTERS]


def fetch_tax_source(source_name: str, source_url: str) -> TaxSourceDocument:
    """Fetch one configured official page; never extract or apply tax values."""
    _validate_source_url(source_url)
    request = Request(
        source_url,
        headers={"User-Agent": "Hesabino/0.14.2 (official tax source review)"},
    )
    try:
        with urlopen(request, timeout=12) as response:
            final_url = response.geturl()
            _validate_source_url(final_url)
            body = response.read(MAX_DOCUMENT_BYTES + 1)
            if len(body) > MAX_DOCUMENT_BYTES:
                raise ValueError("حجم سند منبع از حد مجاز پیش‌نمایش بیشتر است.")
            charset = response.headers.get_content_charset()
            text = _visible_text(_decode_document(body, charset))
            if not text:
                raise ValueError("متن قابل‌نمایشی از منبع دریافت نشد.")
            normalized_text = unicodedata.normalize(
                "NFKC", " ".join(text.split())
            ).casefold()
            if (
                "transferring to the website" in normalized_text
                or "در حال انتقال به سایت مورد نظر هستید" in normalized_text
            ):
                raise ValueError(
                    "منبع به‌جای محتوا پیام انتقال یا محدودیت دسترسی نشان داد؛ "
                    "صفحه را در مرورگر رسمی بررسی کنید."
                )
            return TaxSourceDocument(source_name, source_url, final_url, text)
    except HTTPError as error:
        message = f"پاسخ HTTP {error.code}"
    except URLError as error:
        message = f"خطای ارتباط: {error.reason}"
    except TimeoutError:
        message = "مهلت دریافت منبع به پایان رسید."
    except OSError as error:
        message = f"خطای دریافت منبع: {error}"
    return TaxSourceDocument(source_name, source_url, "", "", message)


def fetch_tax_sources(sources: list[tuple[str, str]]) -> list[TaxSourceDocument]:
    """Fetch configured URLs once each, returning failures alongside successes."""
    documents = []
    seen_urls = set()
    for source_name, source_url in sources:
        if source_url in seen_urls:
            continue
        seen_urls.add(source_url)
        try:
            documents.append(fetch_tax_source(source_name, source_url))
        except ValueError as error:
            documents.append(
                TaxSourceDocument(source_name, source_url, "", "", str(error))
            )
    return documents

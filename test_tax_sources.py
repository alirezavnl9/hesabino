import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from accounting import AccountingBook, LEGACY_VAT_SOURCE_URL, VAT_SOURCE_URL
from app import HesabinoApp
from tax_sources import (
    TaxSourceDocument,
    _visible_text,
    fetch_tax_source,
    fetch_tax_sources,
)


class _FakeHeaders:
    def get_content_charset(self):
        return "utf-8"


class _FakeResponse:
    headers = _FakeHeaders()

    def __init__(self, body, final_url):
        self.body = body
        self.final_url = final_url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self):
        return self.final_url

    def read(self, _limit):
        return self.body


class TaxSourceTests(unittest.TestCase):
    def test_visible_text_omits_scripts_and_styles(self):
        text = _visible_text(
            "<html><style>hidden style</style><body>قانون "
            "<script>hidden script</script> رسمی</body></html>"
        )

        self.assertEqual(text, "قانون\nرسمی")

    def test_rejects_non_https_or_unapproved_source_hosts(self):
        with self.assertRaises(ValueError):
            fetch_tax_source("مأخذ", "http://www.tamin.ir/rates")
        with self.assertRaises(ValueError):
            fetch_tax_source("مأخذ", "https://example.test/rates")

    def test_rejects_pdf_and_empty_document_instead_of_showing_success(self):
        with patch("tax_sources.urlopen") as urlopen:
            urlopen.return_value = _FakeResponse(
                b"%PDF-1.7 data", "https://www.tamin.ir/rate"
            )
            result = fetch_tax_sources([("بیمه", "https://www.tamin.ir/rate")])[0]
            self.assertIn("PDF", result.error)

            urlopen.return_value = _FakeResponse(
                b"<html><script>dynamic page</script></html>",
                "https://www.tamin.ir/rate",
            )
            result = fetch_tax_sources([("بیمه", "https://www.tamin.ir/rate")])[0]
            self.assertIn("متن قابل‌نمایشی", result.error)

    @patch("tax_sources.urlopen")
    def test_transfer_placeholder_is_reported_as_unavailable(self, urlopen):
        for placeholder in (
            "Transferring to the website...",
            "در ﺣﺎل اﻧﺘﻘﺎل ﺑﻪ ﺳﺎﯾﺖ ﻣﻮرد ﻧﻈﺮ ﻫﺴﺘﯿﺪ...",
        ):
            with self.subTest(placeholder=placeholder):
                urlopen.return_value = _FakeResponse(
                    f"<html><body>{placeholder}</body></html>".encode(),
                    "https://www.tamin.ir/rate",
                )

                result = fetch_tax_sources(
                    [("بیمه", "https://www.tamin.ir/rate")]
                )[0]

                self.assertIn("محدودیت دسترسی", result.error)
                self.assertFalse(result.text)

    @patch("tax_sources.urlopen")
    def test_fetch_returns_visible_document_without_extracting_values(self, urlopen):
        urlopen.return_value = _FakeResponse(
            "<html><body>نرخ رسمی <b>۱۰</b> درصد</body></html>".encode(),
            "https://www.intamedia.ir/rate",
        )

        result = fetch_tax_source("سازمان امور مالیاتی", "https://www.intamedia.ir/rate")

        self.assertEqual(result.text, "نرخ رسمی\n۱۰\nدرصد")
        self.assertEqual(result.final_url, "https://www.intamedia.ir/rate")
        self.assertFalse(result.error)

    @patch("tax_sources.urlopen")
    def test_http_failure_is_reported_and_duplicate_urls_are_fetched_once(self, urlopen):
        urlopen.side_effect = HTTPError(
            "https://www.tamin.ir/rate", 404, "Not Found", {}, None
        )
        sources = [
            ("بیمه", "https://www.tamin.ir/rate"),
            ("بیمه تکمیلی", "https://www.tamin.ir/rate"),
        ]

        results = fetch_tax_sources(sources)

        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], TaxSourceDocument)
        self.assertIn("404", results[0].error)
        urlopen.assert_called_once()

    @patch("tax_sources.urlopen")
    def test_network_failure_is_reported(self, urlopen):
        urlopen.side_effect = URLError("offline")

        result = fetch_tax_sources([("بیمه", "https://www.tamin.ir/rate")])[0]

        self.assertIn("offline", result.error)

    @patch("tax_sources.urlopen")
    def test_rejects_redirect_outside_approved_domains(self, urlopen):
        urlopen.return_value = _FakeResponse(
            b"<html><body>content</body></html>",
            "https://example.test/redirected",
        )

        with self.assertRaises(ValueError):
            fetch_tax_source("مأخذ", "https://www.tamin.ir/rate")

    def test_rejecting_confirmation_keeps_saved_tax_settings_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            book = AccountingBook(Path(directory) / "tax-settings.db")
            original = book.tax_settings()
            app = object.__new__(HesabinoApp)
            app.book = book
            app.root = object()

            brackets = json.loads(original["income_tax_brackets"]["setting_value"])
            values = {
                "vat": "10",
                "employee": "7",
                "employer": "20",
                "exemption": str(brackets[0][0]),
                "effective_from": original["income_tax_brackets"]["effective_from"],
                "source_name": original["income_tax_brackets"]["source_name"],
                "source_url": original["income_tax_brackets"]["source_url"],
            }
            values.update({
                f"limit_{index}": str(limit)
                for index, (limit, _rate) in enumerate(brackets[1:-1], start=1)
            })
            values.update({
                f"rate_{index}": str(rate)
                for index, (_limit, rate) in enumerate(brackets[1:], start=1)
            })
            app.tax_settings_fields = {
                key: (type("Value", (), {"get": lambda self, value=value: value})(), None)
                for key, value in values.items()
            }

            with patch("app.messagebox.askyesno", return_value=False) as confirm:
                app.save_tax_settings()

            confirm.assert_called_once()
            self.assertIn("قبل:", confirm.call_args.args[1])
            self.assertEqual(book.tax_settings(), original)

    def test_legacy_vat_source_url_is_migrated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tax-settings.db"
            AccountingBook(path)
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    UPDATE tax_settings SET source_url=?
                    WHERE setting_key='vat_rate_percent'
                    """,
                    (LEGACY_VAT_SOURCE_URL,),
                )
                connection.commit()
            finally:
                connection.close()

            migrated = AccountingBook(path).tax_settings()["vat_rate_percent"]

        self.assertEqual(migrated["source_url"], VAT_SOURCE_URL)


if __name__ == "__main__":
    unittest.main()

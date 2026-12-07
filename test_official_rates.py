import unittest
from decimal import Decimal
from unittest.mock import patch
from urllib.error import URLError

from app import HesabinoApp
from official_rates import (
    ECB_RATES_URL,
    ReferenceRates,
    _parse_rates,
    fetch_reference_rates,
)


class _FakeResponse:
    def __init__(self, body, final_url=ECB_RATES_URL):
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


class _FakeControl:
    def __init__(self):
        self.value = None
        self.rows = []

    def configure(self, **options):
        self.value = options

    def set(self, value):
        self.value = value

    def get_children(self):
        return tuple(range(len(self.rows)))

    def delete(self, *_items):
        self.rows.clear()

    def insert(self, _parent, _position, values):
        self.rows.append(values)


class OfficialRatesTests(unittest.TestCase):
    def test_parses_dated_ecb_rates_against_euro_without_inventing_irr(self):
        xml_data = b"""
        <Envelope xmlns="urn:ecb">
          <Cube><Cube time="2026-12-01">
            <Cube currency="USD" rate="1.0907"/>
            <Cube currency="JPY" rate="174.37"/>
          </Cube></Cube>
        </Envelope>
        """

        rate_date, rates = _parse_rates(xml_data)

        self.assertEqual(rate_date, "2026-12-01")
        self.assertEqual(rates["USD"], Decimal("1.0907"))
        self.assertNotIn("IRR", rates)

    def test_rejects_malformed_or_unsafe_ecb_xml(self):
        with self.assertRaisesRegex(ValueError, "ساختار"):
            _parse_rates(b"<Envelope><Cube currency='USD' rate='1.1'>")
        with self.assertRaisesRegex(ValueError, "غیرمجاز"):
            _parse_rates(b"<!DOCTYPE x [<!ENTITY e 'x'>]><x/>")
        with self.assertRaisesRegex(ValueError, "تکراری"):
            _parse_rates(
                b'<x><Cube time="2026-12-01"><Cube currency="USD" rate="1"/>'
                b'<Cube currency="USD" rate="2"/></Cube></x>'
            )
        with self.assertRaisesRegex(ValueError, "معتبر"):
            _parse_rates(
                b'<x><Cube time="2026-12-01">'
                b'<Cube currency="USD" rate="-1"/></Cube></x>'
            )

    @patch("official_rates.urlopen")
    def test_fetch_returns_rates_and_rejects_off_domain_redirects(self, urlopen):
        body = (
            b'<x><Cube time="2026-12-01">'
            b'<Cube currency="USD" rate="1.0907"/></Cube></x>'
        )
        urlopen.return_value = _FakeResponse(body)
        result = fetch_reference_rates()

        self.assertFalse(result.error)
        self.assertEqual(result.rates["USD"], Decimal("1.0907"))
        self.assertEqual(result.source_url, ECB_RATES_URL)

        urlopen.return_value = _FakeResponse(body, "https://example.test/rates")
        redirected = fetch_reference_rates()
        self.assertIn("منبع رسمی", redirected.error)
        self.assertEqual(redirected.rates, {})

    @patch("official_rates.urlopen")
    def test_network_failure_is_explicit_and_does_not_return_stale_rates(self, urlopen):
        urlopen.side_effect = URLError("offline")

        result: ReferenceRates = fetch_reference_rates()

        self.assertIn("offline", result.error)
        self.assertEqual(result.rates, {})

    @patch("official_rates.urlopen")
    def test_oversized_response_is_rejected(self, urlopen):
        from official_rates import MAX_XML_BYTES

        urlopen.return_value = _FakeResponse(b"x" * (MAX_XML_BYTES + 1))

        result = fetch_reference_rates()

        self.assertIn("حد مجاز", result.error)
        self.assertEqual(result.rates, {})

    def test_ui_keeps_previous_rates_and_identifies_their_date_on_failure(self):
        app = object.__new__(HesabinoApp)
        app.reference_rates_button = _FakeControl()
        app.reference_rates_status_var = _FakeControl()
        app.reference_rates_tree = _FakeControl()
        app._show_reference_rates(
            ReferenceRates(
                "2026-12-01",
                "EUR",
                {"USD": Decimal("1.0907")},
                ECB_RATES_URL,
            )
        )
        displayed_rows = list(app.reference_rates_tree.rows)

        app._show_reference_rates(
            ReferenceRates("", "EUR", {}, ECB_RATES_URL, "offline")
        )

        self.assertEqual(app.reference_rates_tree.rows, displayed_rows)
        self.assertIn("2026-12-01", app.reference_rates_status_var.value)
        self.assertEqual(app.reference_rates_button.value["state"], "normal")


if __name__ == "__main__":
    unittest.main()

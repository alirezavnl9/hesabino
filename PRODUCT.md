# Product

<!-- impeccable:product-schema 1 -->

## Platform

Desktop application (Tkinter; Windows portable and installer packages).

## Users

Small and medium business owners and their accountants/bookkeepers in Iran, using the app to record and review routine business accounting.

## Product Purpose

Hesabino provides Persian-language desktop accounting for recording and tracking journal entries, invoices, receipts and payments, and financial reports.

## Positioning

A local-first Persian accounting desktop app. Company accounting data remains on the user's device; optional online requests are user-initiated and read-only.

## Operating Context

Users work in Persian and enter dates in the Solar Hijri calendar and monetary values in Iranian rials. Common workflows include balanced journal entries, purchase and sales invoices, credit and check settlements, inventory, bank reconciliation, and period-based reports.

## Capabilities and Constraints

- The existing accounting, invoicing, inventory, check, reconciliation, reporting, and calculation workflows and their business logic must be preserved through the visual redesign.
- Accounting data stays local; the product has no cloud synchronization.
- Online rates and official-source pages are fetched only on user request. No company accounting data is sent with those requests, and retrieved values are not automatically applied.
- The application has real feature limitations documented in README.md; the interface must not imply unsupported capabilities.
- The current desktop application is built with Python and Tkinter; Windows portable and installer packages are release deliverables.

## Brand Commitments

Keep the Hesabino name and existing logo asset (`assets/hesabino_logo.png`).

## Evidence on Hand

- Runnable application and existing feature copy: `app.py`, `README.md`.
- Existing product logo: `assets/hesabino_logo.png`; application icon: `assets/hesabino.ico`.
- Existing regression tests: `test_accounting.py`, `test_official_rates.py`, and `test_tax_sources.py`.
- No product-specific accessibility requirements were identified in the interview.

## Product Principles

- Keep accounting records accurate and internally consistent.
- Make routine Persian accounting workflows understandable and efficient for both owners and accounting staff.
- Keep company data under local user control.
- Distinguish verified product capabilities from estimates, limitations, and user-reviewed external information.

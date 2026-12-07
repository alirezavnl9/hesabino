"""Educational accounting and payroll/tax estimate formulas."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable


def _money(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def vat_calculation(base_amount: int, rate_percent: Decimal) -> dict[str, int]:
    if base_amount < 0 or rate_percent < 0:
        raise ValueError("مبلغ پایه و نرخ باید منفی نباشند.")
    tax = _money(Decimal(base_amount) * rate_percent / Decimal(100))
    return {"base": base_amount, "tax": tax, "total": base_amount + tax}


def payroll_calculation(
    gross_pay: int,
    employee_insurance_percent: Decimal,
    income_tax_percent: Decimal,
    other_deductions: int = 0,
    employer_insurance_percent: Decimal = Decimal(0),
) -> dict[str, int]:
    rates = (
        employee_insurance_percent,
        income_tax_percent,
        employer_insurance_percent,
    )
    if gross_pay < 0 or other_deductions < 0 or any(rate < 0 for rate in rates):
        raise ValueError("مبالغ و نرخ‌ها باید منفی نباشند.")
    employee_insurance = _money(
        Decimal(gross_pay) * employee_insurance_percent / Decimal(100)
    )
    income_tax = _money(Decimal(gross_pay) * income_tax_percent / Decimal(100))
    employer_insurance = _money(
        Decimal(gross_pay) * employer_insurance_percent / Decimal(100)
    )
    net_pay = gross_pay - employee_insurance - income_tax - other_deductions
    if net_pay < 0:
        raise ValueError("جمع کسورات نمی‌تواند از حقوق ناخالص بیشتر باشد.")
    return {
        "gross": gross_pay,
        "employee_insurance": employee_insurance,
        "income_tax": income_tax,
        "other_deductions": other_deductions,
        "net_pay": net_pay,
        "employer_insurance": employer_insurance,
        "employer_cost": gross_pay + employer_insurance,
    }


def progressive_income_tax(taxable_income: int, brackets: Iterable[tuple[int | None, Decimal]]) -> int:
    if taxable_income < 0:
        raise ValueError("درآمد مشمول مالیات نمی‌تواند منفی باشد.")
    normalized = list(brackets)
    if not normalized:
        raise ValueError("پلکان‌های مالیاتی باید مشخص شوند.")
    if normalized[-1][0] is not None or any(
        upper_limit is None for upper_limit, _ in normalized[:-1]
    ):
        raise ValueError("آخرین پلکان مالیاتی باید سقف نداشته باشد.")

    previous_limit = 0
    tax = 0
    for index, (upper_limit, rate) in enumerate(normalized):
        if not rate.is_finite() or rate < 0 or rate > 100:
            raise ValueError("نرخ‌های پلکانی باید بین صفر تا صد باشند.")
        is_last = index == len(normalized) - 1
        if upper_limit is None:
            if not is_last:
                raise ValueError("پلکان بدون سقف باید آخرین پلکان باشد.")
            taxable_in_band = max(0, taxable_income - previous_limit)
        else:
            if upper_limit <= previous_limit:
                raise ValueError("سقف پلکان‌ها باید به ترتیب صعودی باشند.")
            taxable_in_band = max(0, min(taxable_income, upper_limit) - previous_limit)
        tax += _money(Decimal(taxable_in_band) * rate / Decimal(100))
        if upper_limit is not None:
            previous_limit = upper_limit
        if upper_limit is None or taxable_income <= upper_limit:
            break
    return tax


def payroll_calculation_1405(
    gross_pay: int,
    employee_insurance_percent: Decimal,
    employer_insurance_percent: Decimal,
    brackets: Iterable[tuple[int | None, Decimal]],
    other_deductions: int = 0,
) -> dict[str, int]:
    rates = (employee_insurance_percent, employer_insurance_percent)
    if gross_pay < 0 or other_deductions < 0 or any(
        not rate.is_finite() or rate < 0 or rate > 100 for rate in rates
    ):
        raise ValueError("مبالغ نامنفی و نرخ بیمه بین صفر تا صد وارد کنید.")
    employee_insurance = _money(
        Decimal(gross_pay) * employee_insurance_percent / Decimal(100)
    )
    employer_insurance = _money(
        Decimal(gross_pay) * employer_insurance_percent / Decimal(100)
    )
    taxable_income = max(0, gross_pay - employee_insurance)
    income_tax = progressive_income_tax(taxable_income, brackets)
    net_pay = gross_pay - employee_insurance - income_tax - other_deductions
    if net_pay < 0:
        raise ValueError("جمع کسورات نمی‌تواند از حقوق ناخالص بیشتر باشد.")
    return {
        "gross": gross_pay,
        "taxable_income": taxable_income,
        "employee_insurance": employee_insurance,
        "income_tax": income_tax,
        "other_deductions": other_deductions,
        "net_pay": net_pay,
        "employer_insurance": employer_insurance,
        "employer_cost": gross_pay + employer_insurance,
    }


def straight_line_depreciation(
    acquisition_cost: int, salvage_value: int, useful_life_months: int
) -> int:
    if acquisition_cost < 0 or salvage_value < 0:
        raise ValueError("مبلغ دارایی و ارزش اسقاط باید منفی نباشند.")
    if salvage_value > acquisition_cost or useful_life_months <= 0:
        raise ValueError("ارزش اسقاط نباید از بهای دارایی بیشتر باشد و عمر باید مثبت باشد.")
    return _money(
        Decimal(acquisition_cost - salvage_value) / Decimal(useful_life_months)
    )


def break_even_units(fixed_costs: int, selling_price: int, variable_cost: int) -> int:
    if min(fixed_costs, selling_price, variable_cost) < 0:
        raise ValueError("مبالغ باید منفی نباشند.")
    contribution = selling_price - variable_cost
    if contribution <= 0:
        raise ValueError("قیمت فروش باید از هزینه متغیر هر واحد بیشتر باشد.")
    return (fixed_costs + contribution - 1) // contribution

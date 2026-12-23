"""Deterministic invoice field extraction.

Everything that can be read by pattern is read here: invoice number, dates, currency, subtotal, tax,
total and line items. Where a field matches more than one distinct value, or a date uses a
day/month order that cannot be resolved, the field is left empty and an `ambiguous_*` issue is
recorded. Ambiguity is routed to human review instead of being resolved by guessing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from docsense.extraction.invoice_model import MAX_AMOUNT, line_is_consistent

_AMOUNT = r"(?P<{name}>\d{{1,3}}(?:,\d{{3}})+\.\d{{2}}|\d+\.\d{{2}})"
_SYMBOL = r"(?P<sym>[$€£])?"
_CODE = r"(?P<code>USD|EUR|GBP)?"

_SUBTOTAL_RE = re.compile(
    rf"(?im)^\s*subtotal\s*:?\s*[$€£]?\s*{_AMOUNT.format(name='amt')}\s*(?:USD|EUR|GBP)?\s*$"
)
_TAX_RE = re.compile(
    rf"(?im)^\s*(?:sales\s+|vat\s+|gst\s+)?tax(?:\s*\([^)\n]*\))?\s*:?\s*[$€£]?\s*"
    rf"{_AMOUNT.format(name='amt')}\s*(?:USD|EUR|GBP)?\s*$"
)
_TOTAL_RE = re.compile(
    rf"(?im)^\s*(?:grand\s+)?(?:total|amount\s+due|balance\s+due)(?:\s+due|\s+amount)?\s*:?\s*"
    rf"{_SYMBOL}\s*{_AMOUNT.format(name='amt')}\s*{_CODE}\s*$"
)
_INVOICE_NUMBER_RE = re.compile(
    r"(?im)\binvoice\s*(?:no\b\.?|number\b|#|id\b)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-/]{1,31})\b"
)
_DATE_VALUE = (
    r"(?P<{name}>\d{{4}}-\d{{2}}-\d{{2}}|[A-Za-z]{{3,9}}\.? \d{{1,2}},? \d{{4}}"
    r"|\d{{1,2}} [A-Za-z]{{3,9}}\.? \d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{4}})"
)
_INVOICE_DATE_RE = re.compile(
    rf"(?im)^\s*(?:invoice\s+date|date\s+of\s+issue|date)\s*:?\s*{_DATE_VALUE.format(name='d')}\s*$"
)
_DUE_DATE_RE = re.compile(rf"(?im)^\s*due\s+date\s*:?\s*{_DATE_VALUE.format(name='d')}\s*$")
_CODE_IN_TEXT_RE = re.compile(r"\b(USD|EUR|GBP)\b")
_LINE_RE = re.compile(
    r"(?m)^\s*(?P<desc>[A-Za-z][^\n]{1,120}?)\s+"
    r"(?P<qty>\d+(?:\.\d{1,3})?)\s+(?:(?P<unit_name>[A-Za-z]{1,6})\.?\s+)?"
    r"(?P<unit>\d[\d,]*\.\d{2,4})\s+(?P<amount>\d[\d,]*\.\d{2})\s*$"
)
_SYMBOL_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}
_DATE_FORMATS = ("%Y-%m-%d", "%b %d %Y", "%B %d %Y", "%d %b %Y", "%d %B %Y")


@dataclass(frozen=True)
class RuleLine:
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    consistent: bool


@dataclass
class RuleExtraction:
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    lines: list[RuleLine] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def extract_invoice_rules(text: str) -> RuleExtraction:
    result = RuleExtraction()
    issues: set[str] = set()

    numbers = _distinct(match.group(1) for match in _INVOICE_NUMBER_RE.finditer(text))
    if len(numbers) == 1:
        result.invoice_number = numbers[0]
    elif len(numbers) > 1:
        issues.add("ambiguous_invoice_number")

    result.invoice_date = _single_date(_INVOICE_DATE_RE, text, "invoice_date", issues)
    result.due_date = _single_date(_DUE_DATE_RE, text, "due_date", issues)

    totals = [_money(match.group("amt")) for match in _TOTAL_RE.finditer(text)]
    totals_distinct = _distinct(totals)
    if len(totals_distinct) == 1:
        result.total = totals_distinct[0]
    elif len(totals_distinct) > 1:
        issues.add("ambiguous_total")

    subtotals = _distinct(_money(m.group("amt")) for m in _SUBTOTAL_RE.finditer(text))
    if len(subtotals) == 1:
        result.subtotal = subtotals[0]
    elif len(subtotals) > 1:
        issues.add("ambiguous_subtotal")

    taxes = _distinct(_money(m.group("amt")) for m in _TAX_RE.finditer(text))
    if len(taxes) == 1:
        result.tax = taxes[0]
    elif len(taxes) > 1:
        issues.add("ambiguous_tax")

    result.currency = _currency(text, _TOTAL_RE, issues)

    for match in _LINE_RE.finditer(text):
        quantity = _decimal(match.group("qty"))
        unit_price = _decimal(match.group("unit"))
        amount = _money(match.group("amount"))
        if quantity is None or unit_price is None or amount is None:
            continue
        result.lines.append(
            RuleLine(
                description=match.group("desc").strip(),
                quantity=quantity,
                unit_price=unit_price,
                amount=amount,
                consistent=line_is_consistent(quantity, unit_price, amount),
            )
        )
    if any(not line.consistent for line in result.lines):
        issues.add("line_amount_mismatch")

    result.issues = sorted(issues)
    return result


# -- helpers --------------------------------------------------------------------------------------


def _distinct[T](values: Iterable[T]) -> list[T]:
    seen: list[T] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def _money(raw: str) -> Decimal | None:
    value = _decimal(raw.replace(",", ""))
    if value is None or not value.is_finite() or abs(value) >= MAX_AMOUNT:
        return None
    return value.quantize(Decimal("0.01"))


def _decimal(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() and abs(value) < MAX_AMOUNT else None


def _single_date(
    pattern: re.Pattern[str], text: str, field_name: str, issues: set[str]
) -> date | None:
    raw_values = _distinct(match.group("d") for match in pattern.finditer(text))
    if not raw_values:
        return None
    if len(raw_values) > 1:
        issues.add(f"ambiguous_{field_name}")
        return None
    raw = raw_values[0]
    if "/" in raw:
        # 03/04/2026 could be March 4 or April 3; rules refuse to choose.
        issues.add(f"ambiguous_{field_name}")
        return None
    return parse_date(raw)


def parse_date(raw: str) -> date | None:
    cleaned = raw.replace(",", "").replace(".", "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _currency(text: str, total_re: re.Pattern[str], issues: set[str]) -> str | None:
    total_codes: set[str] = set()
    for match in total_re.finditer(text):
        if match.group("sym"):
            total_codes.add(_SYMBOL_CURRENCY[match.group("sym")])
        if match.group("code"):
            total_codes.add(match.group("code"))
    if len(total_codes) > 1:
        issues.add("ambiguous_currency")
        return None
    if total_codes:
        return total_codes.pop()
    codes = _distinct(_CODE_IN_TEXT_RE.findall(text))
    if len(codes) == 1:
        return codes[0]
    return None

"""Typed invoice record with per-field validation and arithmetic consistency checks."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ALLOWED_CURRENCIES = frozenset({"USD", "EUR", "GBP", "CAD", "AUD", "CHF", "SEK", "NOK", "DKK"})
_INVOICE_NUMBER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-/]{1,31}$")
_CENT = Decimal("0.01")
# Numeric(14, 2) columns hold twelve integer digits.
MAX_AMOUNT = Decimal("1000000000000")


def _clean_text(value: str, *, max_length: int) -> str:
    cleaned = "".join(
        ch for ch in unicodedata.normalize("NFC", value) if unicodedata.category(ch) != "Cc"
    )
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        raise ValueError("must not be blank")
    if len(cleaned) > max_length:
        raise ValueError(f"must be at most {max_length} characters")
    return cleaned


def _money(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or abs(value) >= MAX_AMOUNT:
        raise ValueError("is out of range")
    if value < 0:
        raise ValueError("must not be negative")
    if value != value.quantize(_CENT):
        raise ValueError("must have at most two decimal places")
    return value


def line_is_consistent(quantity: Decimal, unit_price: Decimal, amount: Decimal) -> bool:
    """quantity x unit price matches the line amount, allowing for a rounded unit price."""
    tolerance = Decimal("0.01") + Decimal("0.005") * quantity
    return abs(quantity * unit_price - amount) <= tolerance


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    description: str
    quantity: Decimal = Field(gt=0, lt=MAX_AMOUNT)
    unit_price: Decimal = Field(ge=0, lt=MAX_AMOUNT)
    amount: Decimal = Field(ge=0)

    @field_validator("description")
    @classmethod
    def _description(cls, value: str) -> str:
        return _clean_text(value, max_length=300)

    @field_validator("amount")
    @classmethod
    def _amount(cls, value: Decimal) -> Decimal:
        money = _money(value)
        assert money is not None
        return money


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    lines: list[LineItem] = Field(default_factory=list, max_length=200)

    @field_validator("vendor_name")
    @classmethod
    def _vendor(cls, value: str | None) -> str | None:
        return None if value is None else _clean_text(value, max_length=200)

    @field_validator("invoice_number")
    @classmethod
    def _number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not _INVOICE_NUMBER_RE.match(cleaned):
            raise ValueError("must be 2-32 letters, digits, '-' or '/'")
        return cleaned

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value not in ALLOWED_CURRENCIES:
            raise ValueError(f"unsupported currency {value!r}")
        return value

    @field_validator("subtotal", "tax", "total")
    @classmethod
    def _amounts(cls, value: Decimal | None) -> Decimal | None:
        return _money(value)

    @model_validator(mode="after")
    def _dates_in_order(self) -> InvoiceFields:
        if self.invoice_date and self.due_date and self.due_date < self.invoice_date:
            raise ValueError("due_date is before invoice_date")
        return self

    def arithmetic_issues(self, tolerance: Decimal) -> list[str]:
        issues: list[str] = []
        if any(not line_is_consistent(x.quantity, x.unit_price, x.amount) for x in self.lines):
            issues.append("line_amount_mismatch")
        if self.lines and self.subtotal is not None:
            lines_sum = sum((line.amount for line in self.lines), Decimal("0"))
            if abs(lines_sum - self.subtotal) > tolerance:
                issues.append("subtotal_mismatch")
        if (
            self.subtotal is not None
            and self.tax is not None
            and self.total is not None
            and abs(self.subtotal + self.tax - self.total) > tolerance
        ):
            issues.append("total_mismatch")
        return issues

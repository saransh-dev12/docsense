"""Safe, parameterised querying of invoice data.

This is the only path from a model (or an API caller) to invoice data. A filter is a typed object;
every value becomes a bound SQL parameter through SQLAlchemy. There is no string SQL and no field
name that comes from the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Select, and_, func, select, true
from sqlalchemy.orm import Session

from docsense.extraction.invoice_model import ALLOWED_CURRENCIES
from docsense.models import Invoice

MAX_ROWS = 20


class InvoiceFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_contains: str | None = Field(default=None, max_length=100)
    status: Literal["approved", "pending_review"] | None = None
    invoice_date_from: date | None = None
    invoice_date_to: date | None = None
    min_total: Decimal | None = Field(default=None, ge=0)
    max_total: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    limit: int = Field(default=10, ge=0, le=MAX_ROWS)

    @model_validator(mode="after")
    def _ranges(self) -> InvoiceFilter:
        if (
            self.invoice_date_from
            and self.invoice_date_to
            and self.invoice_date_from > self.invoice_date_to
        ):
            raise ValueError("invoice_date_from is after invoice_date_to")
        if (
            self.min_total is not None
            and self.max_total is not None
            and self.min_total > self.max_total
        ):
            raise ValueError("min_total is greater than max_total")
        if self.currency is not None and self.currency not in ALLOWED_CURRENCIES:
            raise ValueError(f"unsupported currency {self.currency!r}")
        if self.vendor_contains is not None:
            self.vendor_contains = self.vendor_contains.strip() or None
        return self


@dataclass(frozen=True)
class CurrencyTotal:
    currency: str | None
    count: int
    total: str


@dataclass(frozen=True)
class InvoiceRow:
    invoice_id: int
    document_id: int
    vendor_name: str | None
    invoice_number: str | None
    invoice_date: str | None
    total: str | None
    currency: str | None
    status: str


@dataclass(frozen=True)
class InvoiceQueryResult:
    totals: list[CurrencyTotal]
    rows: list[InvoiceRow]
    # Matching invoices left out of the totals because they are still waiting for review.
    excluded_pending: int = 0


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _where(filters: InvoiceFilter) -> object:
    conditions = _conditions(filters)
    return and_(*conditions) if conditions else true()


def _conditions(filters: InvoiceFilter) -> list[object]:
    conditions: list[object] = []
    if filters.vendor_contains:
        pattern = f"%{_escape_like(filters.vendor_contains)}%"
        conditions.append(Invoice.vendor_name.ilike(pattern, escape="\\"))
    if filters.status is not None:
        conditions.append(Invoice.status == filters.status)
    if filters.invoice_date_from is not None:
        conditions.append(Invoice.invoice_date >= filters.invoice_date_from)
    if filters.invoice_date_to is not None:
        conditions.append(Invoice.invoice_date <= filters.invoice_date_to)
    if filters.min_total is not None:
        conditions.append(Invoice.total >= filters.min_total)
    if filters.max_total is not None:
        conditions.append(Invoice.total <= filters.max_total)
    if filters.currency is not None:
        conditions.append(Invoice.currency == filters.currency)
    return conditions


def invoice_select(filters: InvoiceFilter) -> Select[tuple[Invoice]]:
    """Rows for the same filter as query_invoices, as ORM objects (used by the invoice list API)."""
    return (
        select(Invoice)
        .where(_where(filters))
        .order_by(Invoice.invoice_date.desc().nulls_last(), Invoice.id.desc())
        .limit(filters.limit)
    )


def query_invoices(session: Session, filters: InvoiceFilter) -> InvoiceQueryResult:
    where = _where(filters)
    excluded_pending = 0
    totals_where = where
    if filters.status is None:
        # Pending invoices include suspected duplicates and broken arithmetic: never add them up.
        pending = and_(where, Invoice.status == "pending_review")
        excluded_pending = session.scalar(select(func.count(Invoice.id)).where(pending)) or 0
        totals_where = and_(where, Invoice.status == "approved")
    totals_stmt: Select[tuple[str | None, int, Decimal | None]] = (
        select(
            Invoice.currency,
            func.count(Invoice.id),
            func.sum(Invoice.total),
        )
        .where(totals_where)
        .group_by(Invoice.currency)
        .order_by(Invoice.currency.asc().nulls_last())
    )
    totals = [
        CurrencyTotal(
            currency=row[0],
            count=int(row[1]),
            total=str((row[2] or Decimal("0")).quantize(Decimal("0.01"))),
        )
        for row in session.execute(totals_stmt)
    ]

    rows: list[InvoiceRow] = []
    if filters.limit > 0:
        for invoice in session.scalars(invoice_select(filters)):
            rows.append(
                InvoiceRow(
                    invoice_id=invoice.id,
                    document_id=invoice.document_id,
                    vendor_name=invoice.vendor_name,
                    invoice_number=invoice.invoice_number,
                    invoice_date=invoice.invoice_date.isoformat() if invoice.invoice_date else None,
                    total=str(invoice.total) if invoice.total is not None else None,
                    currency=invoice.currency,
                    status=invoice.status,
                )
            )
    return InvoiceQueryResult(totals=totals, rows=rows, excluded_pending=int(excluded_pending))

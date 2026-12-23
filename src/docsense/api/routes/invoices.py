"""Invoice listing and totals (public). Filters are typed; the same model backs the agent tool."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import select

from docsense.api import schemas
from docsense.api.deps import SessionDep
from docsense.api.views import invoice_detail, invoice_summary
from docsense.models import Invoice
from docsense.services.invoice_query import InvoiceFilter, invoice_select, query_invoices

router = APIRouter(prefix="/api/invoices", tags=["invoices"])


@router.get("", response_model=schemas.InvoiceQueryResponse)
def list_invoices(
    session: SessionDep,
    vendor: Annotated[str | None, Query(max_length=100)] = None,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(approved|pending_review)$")
    ] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_total: Annotated[Decimal | None, Query(ge=0)] = None,
    max_total: Annotated[Decimal | None, Query(ge=0)] = None,
    currency: Annotated[str | None, Query(pattern="^[A-Z]{3}$")] = None,
    limit: Annotated[int, Query(ge=0, le=20)] = 10,
) -> schemas.InvoiceQueryResponse:
    try:
        filters = InvoiceFilter(
            vendor_contains=vendor,
            status=status_filter,  # type: ignore[arg-type]
            invoice_date_from=date_from,
            invoice_date_to=date_to,
            min_total=min_total,
            max_total=max_total,
            currency=currency,
            limit=limit,
        )
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.errors()[0]["msg"]) from None
    result = query_invoices(session, filters)
    invoices = session.scalars(invoice_select(filters)).all() if filters.limit else []
    return schemas.InvoiceQueryResponse(
        totals=[
            schemas.InvoiceTotals(currency=t.currency, count=t.count, total=t.total)
            for t in result.totals
        ],
        excluded_pending=result.excluded_pending,
        items=[invoice_summary(invoice) for invoice in invoices],
    )


@router.get("/{invoice_id}", response_model=schemas.InvoiceDetail)
def get_invoice(invoice_id: int, session: SessionDep) -> schemas.InvoiceDetail:
    invoice = session.scalar(select(Invoice).where(Invoice.id == invoice_id))
    if invoice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invoice not found")
    return invoice_detail(invoice)

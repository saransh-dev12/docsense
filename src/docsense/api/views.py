"""Turn ORM rows into response models. Nothing here touches the database except lazy relations."""

from __future__ import annotations

from decimal import Decimal

from docsense.api import schemas
from docsense.models import Document, Invoice, LLMTrace, ReviewItem


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def invoice_summary(invoice: Invoice) -> schemas.InvoiceSummary:
    return schemas.InvoiceSummary(
        id=invoice.id,
        document_id=invoice.document_id,
        vendor_name=invoice.vendor_name,
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        due_date=invoice.due_date,
        currency=invoice.currency,
        subtotal=_money(invoice.subtotal),
        tax=_money(invoice.tax),
        total=_money(invoice.total),
        status=invoice.status,
        confidence=invoice.confidence,
        duplicate_of_id=invoice.duplicate_of_id,
    )


def invoice_detail(invoice: Invoice) -> schemas.InvoiceDetail:
    summary = invoice_summary(invoice)
    return schemas.InvoiceDetail(
        **summary.model_dump(),
        lines=[
            schemas.InvoiceLineView(
                position=line.position,
                description=line.description,
                quantity=str(line.quantity),
                unit_price=str(line.unit_price),
                amount=str(line.amount),
            )
            for line in invoice.lines
        ],
        field_provenance=dict(invoice.field_provenance or {}),
    )


def document_summary(document: Document, *, chunk_count: int) -> schemas.DocumentSummary:
    return schemas.DocumentSummary(
        id=document.id,
        title=document.title,
        doc_type=document.doc_type,
        classification_source=document.classification_source,
        is_synthetic=document.is_synthetic,
        injection_flagged=document.injection_flagged,
        chunk_count=chunk_count,
        created_at=document.created_at,
        invoice_status=document.invoice.status if document.invoice else None,
    )


def review_view(item: ReviewItem) -> schemas.ReviewItemView:
    return schemas.ReviewItemView(
        id=item.id,
        document_id=item.document_id,
        document_title=item.document.title,
        status=item.status,
        reasons=list(item.reasons or []),
        proposed=dict(item.proposed or {}),
        resolution=item.resolution,
        created_at=item.created_at,
        resolved_at=item.resolved_at,
    )


def trace_view(trace: LLMTrace, *, full: bool = False) -> schemas.TraceView:
    return schemas.TraceView(
        id=trace.id,
        created_at=trace.created_at,
        kind=trace.kind,
        provider=trace.provider,
        model=trace.model,
        prompt_version=trace.prompt_version,
        outcome=trace.outcome,
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        cost_credits=trace.cost_credits,
        latency_ms=trace.latency_ms,
        tool_calls=list(trace.tool_calls or [])
        if full
        else [{"name": call.get("name")} for call in trace.tool_calls or []],
        citations=list(trace.citations or []),
        question=trace.question if full else None,
        answer_preview=trace.answer_preview if full else None,
        document_id=trace.document_id,
        error_message=trace.error_message,
    )

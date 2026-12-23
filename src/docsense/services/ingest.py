"""Ingestion: validate → dedupe → extract text → classify → chunk → embed → extract → review.

The whole pipeline writes in one transaction that this module commits at the end. A failure to embed
(for example, the daily model budget is exhausted) rolls the document back, so the library never
holds a document that cannot be searched. Model calls are traced and counted in their own
transactions, so they survive that rollback.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from docsense.config import Settings
from docsense.extraction.classify import classify_by_rules
from docsense.extraction.invoice_model import InvoiceFields
from docsense.extraction.invoice_pipeline import InvoiceDecision, decide_invoice, invoice_keys
from docsense.extraction.invoice_rules import extract_invoice_rules
from docsense.ingest.chunking import ChunkDraft, chunk_document, embedding_text
from docsense.ingest.parsing import UploadRejected, parse_upload
from docsense.ingest.sanitize import scan_for_injection, strip_flagged_spans
from docsense.llm.gateway import LLMGateway
from docsense.llm.outputs import ClassificationOutput, InvoiceFieldsOutput
from docsense.llm.prompts import SYSTEM_CLASSIFY, SYSTEM_INVOICE, document_block
from docsense.llm.types import DailyCapExceeded, LLMError
from docsense.models import Chunk, Document, Invoice, InvoiceLine, ReviewItem

EMBED_BATCH_SIZE = 64
INVOICE_PROMPT_CHARS = 6000
CLASSIFY_PROMPT_CHARS = 4000
MIN_LLM_CLASSIFICATION_CONFIDENCE = 0.5


class DuplicateDocument(UploadRejected):
    """The same content was uploaded concurrently; the sha256 unique index rejected the second."""

    def __init__(self) -> None:
        super().__init__(
            409, "an identical document was uploaded at the same time; retry to see it"
        )


@dataclass(frozen=True)
class IngestOutcome:
    document_id: int
    deduplicated: bool
    doc_type: str
    classification_source: str
    invoice_status: str | None
    review_item_id: int | None
    review_reasons: list[str]
    quarantined_chunks: int


def ingest_document(
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    *,
    data: bytes,
    filename: str,
    title: str | None = None,
    is_synthetic: bool = False,
) -> IngestOutcome:
    digest = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(Document).where(Document.sha256 == digest))
    if existing is not None:
        return _outcome_for_existing(session, existing)

    safe_name = safe_filename(filename)
    parsed = parse_upload(data, filename=safe_name, max_pdf_pages=settings.max_pdf_pages)
    text = parsed.text
    drafts = chunk_document(text)
    if not drafts:
        raise UploadRejected(422, "no text could be chunked from the document")

    flagged = [(d.char_start, d.char_end) for d in drafts if scan_for_injection(d.text)]
    model_text = strip_flagged_spans(text, flagged)
    doc_type, classification_source, classification_confidence = _classify(
        gateway, text, model_text
    )
    document_flags = scan_for_injection(text)

    document = Document(
        title=_clean_title(title) or _title_from_filename(safe_name),
        filename=safe_name,
        content_type=parsed.content_type,
        size_bytes=len(data),
        sha256=digest,
        doc_type=doc_type,
        classification_source=classification_source,
        classification_confidence=classification_confidence,
        page_count=parsed.page_count,
        text=text,
        is_synthetic=is_synthetic,
        injection_flagged=bool(document_flags),
    )
    session.add(document)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise DuplicateDocument() from None

    rows = _chunk_rows(document.id, drafts)
    session.add_all(rows)
    session.flush()
    _embed_chunks(gateway, drafts, rows, document_id=document.id)

    reasons: list[str] = []
    if doc_type == "unknown":
        reasons.append("classification_uncertain")
    if document_flags:
        reasons.append("possible_prompt_injection")

    invoice_status: str | None = None
    proposed: dict[str, Any] = {}
    if doc_type == "invoice":
        decision = _extract_invoice(session, gateway, settings, document, text, model_text)
        invoice_status = decision.status
        reasons.extend(decision.reasons)
        proposed["invoice"] = serialize_decision(decision)

    review_item_id: int | None = None
    review_reasons = sorted(set(reasons))
    if review_reasons:
        review = ReviewItem(
            document_id=document.id,
            reasons=review_reasons,
            status="open",
            proposed={"doc_type": doc_type, **proposed},
        )
        session.add(review)
        session.flush()
        review_item_id = int(review.id)

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise DuplicateDocument() from None

    return IngestOutcome(
        document_id=int(document.id),
        deduplicated=False,
        doc_type=doc_type,
        classification_source=classification_source,
        invoice_status=invoice_status,
        review_item_id=review_item_id,
        review_reasons=review_reasons,
        quarantined_chunks=sum(1 for row in rows if row.quarantined),
    )


# -- classification -------------------------------------------------------------------------------


def _classify(gateway: LLMGateway, text: str, model_text: str) -> tuple[str, str, float]:
    rules = classify_by_rules(text)
    if rules.doc_type is not None:
        return rules.doc_type, "rules", rules.confidence
    try:
        traced = gateway.generate(
            kind="classify",
            task="classify",
            system=SYSTEM_CLASSIFY,
            user=document_block("new", "untitled", model_text[:CLASSIFY_PROMPT_CHARS]),
            output_model=ClassificationOutput,
        )
    except (DailyCapExceeded, LLMError):
        return "unknown", "none", 0.0
    if traced.value.confidence < MIN_LLM_CLASSIFICATION_CONFIDENCE:
        return "unknown", "llm", traced.value.confidence
    return traced.value.doc_type, "llm", traced.value.confidence


# -- chunks and embeddings ------------------------------------------------------------------------


def _chunk_rows(document_id: int, drafts: list[ChunkDraft]) -> list[Chunk]:
    rows: list[Chunk] = []
    for draft in drafts:
        signals = scan_for_injection(draft.text)
        rows.append(
            Chunk(
                document_id=document_id,
                ordinal=draft.ordinal,
                section_title=draft.section_title,
                text=draft.text,
                char_start=draft.char_start,
                char_end=draft.char_end,
                content_hash=draft.content_hash,
                quarantined=bool(signals),
                injection_signals=signals,
            )
        )
    return rows


def _embed_chunks(
    gateway: LLMGateway,
    drafts: list[ChunkDraft],
    rows: list[Chunk],
    *,
    document_id: int,
) -> None:
    # Quarantined chunks are never embedded: they cannot be retrieved, so they cost nothing.
    pending = [(draft, row) for draft, row in zip(drafts, rows, strict=True) if not row.quarantined]
    for start in range(0, len(pending), EMBED_BATCH_SIZE):
        batch = pending[start : start + EMBED_BATCH_SIZE]
        texts = [embedding_text(draft) for draft, _ in batch]
        vectors, _ = gateway.embed(texts, purpose="document", document_id=document_id)
        for (_, row), vector in zip(batch, vectors, strict=True):
            row.embedding = vector
            row.embedding_space = gateway.embedding_space


# -- invoices -------------------------------------------------------------------------------------


def _extract_invoice(
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    document: Document,
    text: str,
    model_text: str,
) -> InvoiceDecision:
    rules = extract_invoice_rules(text)
    llm_output: InvoiceFieldsOutput | None = None
    llm_failed = False
    try:
        traced = gateway.generate(
            kind="extract",
            task="extract_invoice",
            system=SYSTEM_INVOICE,
            user=document_block("new", document.title, model_text[:INVOICE_PROMPT_CHARS]),
            output_model=InvoiceFieldsOutput,
            document_id=document.id,
        )
        llm_output = traced.value
    except (DailyCapExceeded, LLMError):
        llm_failed = True

    options = {
        "rules": rules,
        "llm": llm_output,
        "llm_failed": llm_failed,
        "doc_flagged": bool(document.injection_flagged),
        "tolerance": settings.invoice_amount_tolerance,
        "auto_approve_threshold": settings.invoice_auto_approve_confidence,
    }
    first = decide_invoice(**options)
    vendor_key, number_key = invoice_keys(first.fields.vendor_name, first.fields.invoice_number)
    duplicate_of, duplicate_reasons = find_duplicates(
        session, document.id, vendor_key, first.fields
    )
    decision = decide_invoice(**options, extra_reasons=duplicate_reasons)

    fields = decision.fields
    invoice = Invoice(
        document_id=document.id,
        vendor_name=fields.vendor_name,
        vendor_key=vendor_key,
        invoice_number=fields.invoice_number,
        invoice_number_key=number_key,
        invoice_date=fields.invoice_date,
        due_date=fields.due_date,
        currency=fields.currency,
        subtotal=fields.subtotal,
        tax=fields.tax,
        total=fields.total,
        status=decision.status,
        confidence=decision.confidence,
        field_provenance=decision.provenance,
        duplicate_of_id=duplicate_of,
    )
    session.add(invoice)
    session.flush()
    for position, line in enumerate(fields.lines, start=1):
        session.add(
            InvoiceLine(
                invoice_id=invoice.id,
                position=position,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
            )
        )
    session.flush()
    return decision


def find_duplicates(
    session: Session,
    document_id: int,
    vendor_key: str | None,
    fields: InvoiceFields,
) -> tuple[int | None, list[str]]:
    """Same vendor and invoice number is a duplicate; same vendor, total and date is possible."""
    if vendor_key is None:
        return None, []
    reasons: list[str] = []
    duplicate_of: int | None = None
    if fields.invoice_number is not None:
        number_key = invoice_keys(None, fields.invoice_number)[1]
        same_number = session.scalar(
            select(Invoice.id)
            .where(
                Invoice.vendor_key == vendor_key,
                Invoice.invoice_number_key == number_key,
                Invoice.document_id != document_id,
            )
            .order_by(Invoice.id)
            .limit(1)
        )
        if same_number is not None:
            duplicate_of = int(same_number)
            reasons.append("duplicate_invoice")
    if fields.total is not None and fields.invoice_date is not None:
        similar = session.scalar(
            select(Invoice.id)
            .where(
                Invoice.vendor_key == vendor_key,
                Invoice.total == fields.total,
                Invoice.invoice_date == fields.invoice_date,
                Invoice.document_id != document_id,
            )
            .order_by(Invoice.id)
            .limit(1)
        )
        if similar is not None:
            reasons.append("possible_duplicate")
            duplicate_of = duplicate_of or int(similar)
    return duplicate_of, reasons


def serialize_decision(decision: InvoiceDecision) -> dict[str, Any]:
    """JSON-safe snapshot of an extraction, stored on the review item as the 'proposed' value."""
    fields = decision.fields.model_dump(mode="json")
    return {
        "fields": fields,
        "provenance": decision.provenance,
        "confidence": decision.confidence,
        "status": decision.status,
        "reasons": decision.reasons,
    }


# -- helpers --------------------------------------------------------------------------------------


def _outcome_for_existing(session: Session, document: Document) -> IngestOutcome:
    review = session.execute(
        select(ReviewItem.id, ReviewItem.reasons)
        .where(ReviewItem.document_id == document.id, ReviewItem.status == "open")
        .order_by(ReviewItem.id.desc())
        .limit(1)
    ).first()
    invoice_status = session.scalar(
        select(Invoice.status).where(Invoice.document_id == document.id)
    )
    return IngestOutcome(
        document_id=int(document.id),
        deduplicated=True,
        doc_type=document.doc_type,
        classification_source=document.classification_source,
        invoice_status=invoice_status,
        review_item_id=int(review.id) if review is not None else None,
        review_reasons=list(review.reasons) if review is not None else [],
        quarantined_chunks=0,
    )


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._()\-]")


def safe_filename(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/")) or "upload.txt"
    cleaned = _SAFE_NAME.sub("_", base).strip(" .") or "upload.txt"
    return cleaned[:255]


def _title_from_filename(name: str) -> str:
    stem = os.path.splitext(name)[0].replace("_", " ").strip()
    return (stem or "Untitled document")[:300]


def _clean_title(title: str | None) -> str | None:
    if title is None:
        return None
    cleaned = " ".join(title.split())[:300]
    return cleaned or None

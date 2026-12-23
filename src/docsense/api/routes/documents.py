"""Document browsing (public) and upload (admin)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from docsense.api import schemas
from docsense.api.deps import GatewayDep, SessionDep, SettingsDep
from docsense.api.security import require_admin
from docsense.api.views import document_summary, invoice_detail
from docsense.models import Chunk, Document, ReviewItem
from docsense.services.ingest import ingest_document

router = APIRouter(prefix="/api/documents", tags=["documents"])

_UPLOAD_READ_SLACK = 1


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("", response_model=schemas.DocumentPage)
def list_documents(
    session: SessionDep,
    doc_type: schemas.DocType | None = None,
    q: Annotated[str | None, Field(max_length=120)] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
    offset: Annotated[int, Field(ge=0, le=10_000)] = 0,
) -> schemas.DocumentPage:
    conditions = []
    if doc_type is not None:
        conditions.append(Document.doc_type == doc_type)
    if q and q.strip():
        conditions.append(Document.title.ilike(f"%{_escape_like(q.strip())}%", escape="\\"))
    total = session.scalar(select(func.count(Document.id)).where(*conditions)) or 0
    documents = list(
        session.scalars(
            select(Document)
            .where(*conditions)
            .options(selectinload(Document.invoice))
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    counts = _chunk_counts(session, [d.id for d in documents])
    return schemas.DocumentPage(
        items=[document_summary(d, chunk_count=counts.get(d.id, 0)) for d in documents],
        total=int(total),
    )


@router.get("/{document_id}", response_model=schemas.DocumentDetail)
def get_document(document_id: int, session: SessionDep) -> schemas.DocumentDetail:
    document = session.scalar(
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.chunks), selectinload(Document.invoice))
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    review_ids = list(
        session.scalars(select(ReviewItem.id).where(ReviewItem.document_id == document.id))
    )
    summary = document_summary(document, chunk_count=len(document.chunks))
    return schemas.DocumentDetail(
        **summary.model_dump(),
        filename=document.filename,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        page_count=document.page_count,
        classification_confidence=document.classification_confidence,
        chunks=[
            schemas.ChunkView(
                id=chunk.id,
                ordinal=chunk.ordinal,
                section_title=chunk.section_title,
                text=chunk.text,
                quarantined=chunk.quarantined,
                injection_signals=list(chunk.injection_signals or []),
            )
            for chunk in document.chunks
        ],
        invoice=invoice_detail(document.invoice) if document.invoice else None,
        review_item_ids=[int(i) for i in review_ids],
    )


@router.post(
    "",
    response_model=schemas.IngestResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
def upload_document(
    session: SessionDep,
    gateway: GatewayDep,
    settings: SettingsDep,
    response: Response,
    file: Annotated[UploadFile, File(description="PDF or UTF-8 text file")],
    title: Annotated[str | None, Form(max_length=300)] = None,
) -> schemas.IngestResponse:
    limit = settings.max_upload_bytes
    data = file.file.read(limit + _UPLOAD_READ_SLACK)
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"the file is larger than the {limit} byte limit",
        )
    outcome = ingest_document(
        session,
        gateway,
        settings,
        data=data,
        filename=file.filename or "upload.txt",
        title=title,
    )
    payload = schemas.IngestResponse(
        document_id=outcome.document_id,
        deduplicated=outcome.deduplicated,
        doc_type=outcome.doc_type,
        classification_source=outcome.classification_source,
        invoice_status=outcome.invoice_status,
        review_item_id=outcome.review_item_id,
        review_reasons=outcome.review_reasons,
        quarantined_chunks=outcome.quarantined_chunks,
    )
    if outcome.deduplicated:
        # Identical bytes were already stored: report the existing document, not a new one.
        response.status_code = status.HTTP_200_OK
    return payload


def _chunk_counts(session: Session, document_ids: list[int]) -> dict[int, int]:
    if not document_ids:
        return {}
    stmt = (
        select(Chunk.document_id, func.count(Chunk.id))
        .where(Chunk.document_id.in_(document_ids))
        .group_by(Chunk.document_id)
    )
    return {int(doc_id): int(count) for doc_id, count in session.execute(stmt)}

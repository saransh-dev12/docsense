"""LLM trace viewer. Metadata is public; questions, answers and tool arguments are admin-only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from docsense.api import schemas
from docsense.api.deps import SessionDep
from docsense.api.security import is_admin
from docsense.api.views import trace_view
from docsense.models import LLMTrace

router = APIRouter(prefix="/api/traces", tags=["traces"])


@router.get("", response_model=schemas.TracePage)
def list_traces(
    session: SessionDep,
    full: Annotated[bool, Depends(is_admin)],
    kind: Annotated[str | None, Query(max_length=20)] = None,
    outcome: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> schemas.TracePage:
    conditions = []
    if kind:
        conditions.append(LLMTrace.kind == kind)
    if outcome:
        conditions.append(LLMTrace.outcome == outcome)
    total = session.scalar(select(func.count(LLMTrace.id)).where(*conditions)) or 0
    rows = session.scalars(
        select(LLMTrace).where(*conditions).order_by(LLMTrace.id.desc()).limit(limit).offset(offset)
    ).all()
    return schemas.TracePage(items=[trace_view(row, full=full) for row in rows], total=int(total))


@router.get("/{trace_id}", response_model=schemas.TraceView)
def get_trace(
    trace_id: int, session: SessionDep, full: Annotated[bool, Depends(is_admin)]
) -> schemas.TraceView:
    row = session.scalar(select(LLMTrace).where(LLMTrace.id == trace_id))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "trace not found")
    return trace_view(row, full=full)

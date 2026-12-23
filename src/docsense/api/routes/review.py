"""Review queue: listing is public; approving and correcting require the admin token."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from docsense.api import schemas
from docsense.api.deps import SessionDep, SettingsDep
from docsense.api.security import require_admin
from docsense.api.views import review_view
from docsense.models import ReviewItem
from docsense.services import review as review_service

router = APIRouter(prefix="/api/review", tags=["review"])


def _item_or_404(session: Session, review_id: int) -> ReviewItem:
    item = session.scalar(
        select(ReviewItem)
        .where(ReviewItem.id == review_id)
        .options(selectinload(ReviewItem.document))
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "review item not found")
    return item


@router.get("", response_model=schemas.ReviewPage)
def list_review_items(
    session: SessionDep,
    status_filter: Annotated[
        str, Query(alias="status", pattern="^(open|approved|corrected)$")
    ] = "open",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> schemas.ReviewPage:
    total = (
        session.scalar(select(func.count(ReviewItem.id)).where(ReviewItem.status == status_filter))
        or 0
    )
    items = session.scalars(
        select(ReviewItem)
        .where(ReviewItem.status == status_filter)
        .options(selectinload(ReviewItem.document))
        .order_by(ReviewItem.created_at.asc(), ReviewItem.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    return schemas.ReviewPage(items=[review_view(item) for item in items], total=int(total))


@router.get("/{review_id}", response_model=schemas.ReviewItemView)
def get_review_item(review_id: int, session: SessionDep) -> schemas.ReviewItemView:
    return review_view(_item_or_404(session, review_id))


@router.post(
    "/{review_id}/approve",
    response_model=schemas.ReviewActionResponse,
    dependencies=[Depends(require_admin)],
)
def approve_review_item(review_id: int, session: SessionDep) -> schemas.ReviewActionResponse:
    _item_or_404(session, review_id)
    item = review_service.approve(session, review_id)
    return schemas.ReviewActionResponse(item=review_view(item), status=item.status)


@router.post(
    "/{review_id}/correct",
    response_model=schemas.ReviewActionResponse,
    dependencies=[Depends(require_admin)],
)
def correct_review_item(
    review_id: int,
    correction: review_service.InvoiceCorrection,
    session: SessionDep,
    settings: SettingsDep,
) -> schemas.ReviewActionResponse:
    _item_or_404(session, review_id)
    item, detail = review_service.correct(session, settings, review_id, correction)
    item = _item_or_404(session, item.id)
    return schemas.ReviewActionResponse(
        item=review_view(item),
        changes=detail["changes"],
        remaining_reasons=detail["remaining_reasons"],
        status=detail["status"],
    )

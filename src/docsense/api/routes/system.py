"""Liveness and configuration summary (public)."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from docsense.api import schemas
from docsense.api.deps import SessionDep, SettingsDep

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=schemas.Health)
def health(session: SessionDep, settings: SettingsDep) -> schemas.Health:
    session.execute(text("SELECT 1"))
    return schemas.Health(
        status="ok",
        database="ok",
        llm_provider=settings.llm_provider,
        generation_model=(
            settings.openrouter_chat_model
            if settings.llm_provider == "openrouter"
            else "fake-extractive-v1"
        ),
        embedding_model=(
            settings.openrouter_embedding_model
            if settings.llm_provider == "openrouter"
            else "fake-feature-hashing-768"
        ),
        admin_enabled=settings.admin_enabled,
        daily_call_cap=settings.llm_daily_call_cap,
    )

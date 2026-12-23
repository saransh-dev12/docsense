"""FastAPI dependency aliases."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from docsense.config import Settings, get_settings
from docsense.db import get_session
from docsense.llm.gateway import LLMGateway
from docsense.services.runtime import ProviderNotConfigured, get_gateway


def gateway_dependency() -> LLMGateway:
    try:
        return get_gateway()
    except ProviderNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]
GatewayDep = Annotated[LLMGateway, Depends(gateway_dependency)]

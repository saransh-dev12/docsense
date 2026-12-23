"""Builds the process-wide model provider and gateway from configuration."""

from __future__ import annotations

from functools import lru_cache

from docsense.config import Settings, get_settings
from docsense.llm.fake import FakeProvider
from docsense.llm.gateway import LLMGateway
from docsense.llm.provider import LLMProvider


class ProviderNotConfigured(Exception):
    pass


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "fake":
        return FakeProvider()
    # Imported lazily so the offline path (tests, CI, demos) never needs the network module.
    from docsense.llm.openrouter import OpenRouterProvider

    key = settings.openrouter_api_key.get_secret_value() if settings.openrouter_api_key else ""
    if not key:
        raise ProviderNotConfigured("LLM_PROVIDER=openrouter requires OPENROUTER_API_KEY")
    return OpenRouterProvider(
        api_key=key,
        base_url=settings.openrouter_base_url,
        chat_model=settings.openrouter_chat_model,
        embedding_model=settings.openrouter_embedding_model,
        timeout_seconds=settings.llm_timeout_seconds,
        app_title=settings.openrouter_app_title,
    )


@lru_cache
def get_gateway() -> LLMGateway:
    settings = get_settings()
    return LLMGateway(build_provider(settings), daily_cap=settings.llm_daily_call_cap)

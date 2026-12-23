"""Shared fixtures. Database tests need TEST_DATABASE_URL: a database that tests may wipe."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from helpers import TEST_ADMIN_TOKEN

from docsense.config import Settings, get_settings
from docsense.db import reset_engine_cache, session_scope
from docsense.services.maintenance import truncate_application_data
from docsense.services.runtime import get_gateway

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "db: needs TEST_DATABASE_URL (a disposable database)")


def _reset_caches() -> None:
    get_settings.cache_clear()
    reset_engine_cache()
    get_gateway.cache_clear()
    from docsense.api.security import reset_limiter

    reset_limiter()


@pytest.fixture
def configured_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Point the application at the test database with the fake provider and a known admin token."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("ADMIN_TOKEN", TEST_ADMIN_TOKEN)
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_DAILY_CALL_CAP", "100000")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    _reset_caches()
    yield get_settings()
    _reset_caches()


@pytest.fixture
def clean_db(configured_env: Settings) -> None:
    with session_scope() as session:
        truncate_application_data(session)

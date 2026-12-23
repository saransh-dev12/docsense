"""Operational helpers: truncating application data (used by the eval runner and `reset-data`)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

APP_TABLES = (
    "documents",
    "chunks",
    "invoices",
    "invoice_lines",
    "review_items",
    "llm_traces",
    "llm_daily_usage",
    "client_daily_usage",
)


def truncate_application_data(session: Session) -> None:
    """Remove every row the application writes. Schema and migrations are left alone."""
    session.execute(text(f"TRUNCATE {', '.join(APP_TABLES)} RESTART IDENTITY CASCADE"))
    session.commit()

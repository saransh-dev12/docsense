"""Service flows against a real PostgreSQL + pgvector database (marker: db)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from helpers import SAMPLES, load_jsonl, manifest
from pydantic import ValidationError
from sqlalchemy import func, select

from docsense.agent.service import run_agent
from docsense.config import Settings
from docsense.db import session_scope
from docsense.llm.fake import FakeProvider
from docsense.llm.gateway import LLMGateway
from docsense.llm.types import DailyCapExceeded
from docsense.models import Chunk, Document, Invoice, LLMTrace, ReviewItem
from docsense.qa.service import answer_question
from docsense.services.invoice_query import InvoiceFilter, query_invoices
from docsense.services.review import InvoiceCorrection, approve, correct
from docsense.services.seeding import seed_manifest

pytestmark = pytest.mark.db


def make_gateway(cap: int = 100_000) -> LLMGateway:
    return LLMGateway(FakeProvider(), daily_cap=cap)


@pytest.fixture
def seeded(clean_db: None, configured_env: Settings) -> None:
    report = seed_manifest(SAMPLES, make_gateway(), configured_env)
    assert report.rejected == {}


def test_seeding_twice_deduplicates_every_document(
    clean_db: None, configured_env: Settings
) -> None:
    gateway = make_gateway()
    first = seed_manifest(SAMPLES, gateway, configured_env)
    second = seed_manifest(SAMPLES, gateway, configured_env)
    total = len(manifest())
    assert first.created == len(first.outcomes) == total
    assert second.created == 0
    assert second.deduplicated == total


def test_seeded_invoices_match_the_labelled_review_outcomes(seeded: None) -> None:
    with session_scope() as session:
        for row in load_jsonl("extraction"):
            document = session.scalar(select(Document).where(Document.title == row["document"]))
            assert document is not None, row["id"]
            assert document.invoice is not None, row["id"]
            assert document.invoice.status == row["expected_status"], row["id"]
            reasons = {reason for item in document.review_items for reason in item.reasons}
            assert set(row["expected_reasons"]) <= reasons, row["id"]


def test_a_question_outside_the_library_is_refused(seeded: None, configured_env: Settings) -> None:
    with session_scope() as session:
        verdict = answer_question(
            session, make_gateway(), configured_env, question="What is the capital of France?"
        ).verdict
    assert verdict.status == "refused"
    assert verdict.citations == []


def test_answers_cite_stored_chunks(seeded: None, configured_env: Settings) -> None:
    row = next(r for r in load_jsonl("answers") if r["id"] == "ret-menu-halloumi")
    with session_scope() as session:
        verdict = answer_question(
            session, make_gateway(), configured_env, question=row["question"]
        ).verdict
        assert verdict.status == "answered"
        assert row["must_contain"] in (verdict.answer or "")
        chunk_ids = {
            int(c.id.split(":", 1)[1]) for c in verdict.citations if c.id.startswith("chunk:")
        }
        assert chunk_ids
        stored = set(session.scalars(select(Chunk.id).where(Chunk.id.in_(chunk_ids))).all())
        assert stored == chunk_ids


def test_invoice_filter_refuses_unknown_fields_and_large_limits() -> None:
    with pytest.raises(ValidationError):
        InvoiceFilter(limit=500)
    with pytest.raises(ValidationError):
        InvoiceFilter.model_validate({"vendor_contains": "x", "sql": "drop table invoices"})


def test_vendor_filter_treats_wildcards_as_plain_text(seeded: None) -> None:
    with session_scope() as session:
        assert query_invoices(session, InvoiceFilter(vendor_contains="%")).rows == []
        assert query_invoices(session, InvoiceFilter(vendor_contains="_")).rows == []


def test_invoice_totals_are_never_mixed_across_currencies(seeded: None) -> None:
    with session_scope() as session:
        result = query_invoices(session, InvoiceFilter(limit=20))
    currencies = [total.currency for total in result.totals]
    assert len(currencies) == len(set(currencies))
    assert all(Decimal(total.total) >= 0 for total in result.totals)


def test_agent_answers_an_aggregate_question_from_the_invoice_query(
    seeded: None, configured_env: Settings
) -> None:
    with session_scope() as session:
        result = run_agent(
            session,
            make_gateway(),
            configured_env,
            question="How much did we spend with Harbor Produce Co in total?",
        )
    assert result.steps
    assert result.steps[0].tool == "query_invoices"
    assert result.verdict.status == "answered"
    assert any(
        c.id.startswith("query:") or c.id.startswith("invoice:") for c in result.verdict.citations
    )


def test_approving_a_review_item_approves_its_invoice(
    seeded: None, configured_env: Settings
) -> None:
    with session_scope() as session:
        item = session.scalars(
            select(ReviewItem)
            .where(ReviewItem.status == "open", ReviewItem.reasons.contains(["total_mismatch"]))
            .order_by(ReviewItem.id)
        ).first()
        assert item is not None
        review_id = item.id
        approve(session, review_id)
        session.commit()
    with session_scope() as session:
        item = session.get(ReviewItem, review_id)
        assert item is not None
        assert item.status == "approved"
        assert item.document.invoice is not None
        assert item.document.invoice.status == "approved"


def test_correcting_a_total_to_match_its_lines_clears_the_review(
    seeded: None, configured_env: Settings
) -> None:
    with session_scope() as session:
        item = session.scalars(
            select(ReviewItem)
            .where(ReviewItem.status == "open", ReviewItem.reasons.contains(["total_mismatch"]))
            .order_by(ReviewItem.id)
        ).first()
        assert item is not None
        assert item.document.invoice is not None
        invoice = item.document.invoice
        expected_total = (invoice.subtotal or Decimal("0")) + (invoice.tax or Decimal("0"))
        review_id = item.id
        correct(
            session,
            configured_env,
            review_id,
            InvoiceCorrection(total=expected_total),
        )
        session.commit()
    with session_scope() as session:
        item = session.get(ReviewItem, review_id)
        assert item is not None
        # A resolved item keeps its original reasons as the audit record;
        # the outcome is stored in resolution.
        assert item.status == "corrected"
        assert item.resolution is not None
        assert item.resolution["action"] == "correct"
        assert session.get(Invoice, item.document.invoice.id).status == "approved"


def test_daily_cap_stops_provider_calls_and_is_traced(clean_db: None) -> None:
    gateway = make_gateway(cap=1)
    gateway.embed(["first"], purpose="query")
    with pytest.raises(DailyCapExceeded):
        gateway.embed(["second"], purpose="query")
    with session_scope() as session:
        outcomes = list(session.scalars(select(LLMTrace.outcome)).all())
    assert outcomes.count("ok") == 1
    assert outcomes.count("blocked_daily_cap") == 1


def test_traces_record_provider_name_and_model(seeded: None) -> None:
    with session_scope() as session:
        rows = session.scalars(select(LLMTrace).where(LLMTrace.kind == "embed")).all()
        assert rows
        assert {row.provider for row in rows} == {"fake"}
        assert {row.model for row in rows} == {"fake-feature-hashing-768"}


def test_document_rows_hold_the_synthetic_flag(seeded: None) -> None:
    with session_scope() as session:
        flags = session.scalars(select(Document.is_synthetic)).all()
    assert flags
    assert all(flags)


def test_totals_count_approved_invoices_only(seeded: None) -> None:
    with session_scope() as session:
        result = query_invoices(session, InvoiceFilter(vendor_contains="Harbor Produce", limit=20))
        approved = session.scalar(
            select(func.sum(Invoice.total)).where(
                Invoice.vendor_name.ilike("%Harbor Produce%"), Invoice.status == "approved"
            )
        )
    assert sum(Decimal(t.total) for t in result.totals) == approved
    assert result.excluded_pending > 0


def test_correcting_one_field_does_not_launder_broken_line_arithmetic(
    seeded: None, configured_env: Settings
) -> None:
    with session_scope() as session:
        item = session.scalars(
            select(ReviewItem)
            .where(
                ReviewItem.status == "open",
                ReviewItem.reasons.contains(["line_amount_mismatch"]),
            )
            .order_by(ReviewItem.id)
        ).first()
        assert item is not None
        _, outcome = correct(
            session,
            configured_env,
            item.id,
            InvoiceCorrection(vendor_name="Corrected Vendor Ltd"),
        )
    assert outcome["status"] == "pending_review"
    assert "line_amount_mismatch" in outcome["remaining_reasons"]

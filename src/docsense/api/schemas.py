"""Request and response models for the HTTP API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DocType = Literal["invoice", "menu", "policy", "sop", "other", "unknown"]
SearchDocType = Literal["invoice", "menu", "policy", "sop", "other"]


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    llm_provider: str
    generation_model: str
    embedding_model: str
    admin_enabled: bool
    daily_call_cap: int


class DocumentSummary(BaseModel):
    id: int
    title: str
    doc_type: str
    classification_source: str
    is_synthetic: bool
    injection_flagged: bool
    chunk_count: int
    created_at: datetime
    invoice_status: str | None = None


class ChunkView(BaseModel):
    id: int
    ordinal: int
    section_title: str | None
    text: str
    quarantined: bool
    injection_signals: list[str]


class InvoiceSummary(BaseModel):
    id: int
    document_id: int
    vendor_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    due_date: date | None
    currency: str | None
    subtotal: str | None
    tax: str | None
    total: str | None
    status: str
    confidence: float
    duplicate_of_id: int | None


class InvoiceLineView(BaseModel):
    position: int
    description: str
    quantity: str
    unit_price: str
    amount: str


class InvoiceDetail(InvoiceSummary):
    lines: list[InvoiceLineView]
    field_provenance: dict[str, Any]


class DocumentDetail(DocumentSummary):
    filename: str
    content_type: str
    size_bytes: int
    page_count: int | None
    classification_confidence: float
    chunks: list[ChunkView]
    invoice: InvoiceDetail | None
    review_item_ids: list[int]


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    total: int


class IngestResponse(BaseModel):
    document_id: int
    deduplicated: bool
    doc_type: str
    classification_source: str
    invoice_status: str | None
    review_item_id: int | None
    review_reasons: list[str]
    quarantined_chunks: int


class InvoiceTotals(BaseModel):
    currency: str | None
    count: int
    total: str


class InvoiceQueryResponse(BaseModel):
    totals: list[InvoiceTotals]
    excluded_pending: int = 0
    items: list[InvoiceSummary]


class ReviewItemView(BaseModel):
    id: int
    document_id: int
    document_title: str
    status: str
    reasons: list[str]
    proposed: dict[str, Any]
    resolution: dict[str, Any] | None
    created_at: datetime
    resolved_at: datetime | None


class ReviewActionResponse(BaseModel):
    item: ReviewItemView
    changes: dict[str, Any] = Field(default_factory=dict)
    remaining_reasons: list[str] = Field(default_factory=list)
    status: str


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)
    doc_type: SearchDocType | None = None


class CitationView(BaseModel):
    id: str
    kind: Literal["chunk", "invoice", "query"]
    document_id: int | None
    document_title: str | None
    section_title: str | None
    snippet: str


class AnswerResponse(BaseModel):
    status: Literal["answered", "refused"]
    answer: str | None
    citations: list[CitationView]
    refusal_reason: str | None
    dropped_citation_ids: list[str]
    trace_ids: list[int]


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)


class AgentStepView(BaseModel):
    tool: str
    args: dict[str, Any]
    ok: bool
    evidence_ids: list[str]
    error: str | None


class AgentResponse(AnswerResponse):
    steps: list[AgentStepView]


class TraceView(BaseModel):
    id: int
    created_at: datetime
    kind: str
    provider: str
    model: str
    prompt_version: str
    outcome: str
    input_tokens: int | None
    output_tokens: int | None
    cost_credits: float | None
    latency_ms: int
    tool_calls: list[dict[str, Any]]
    citations: list[str]
    question: str | None
    answer_preview: str | None
    document_id: int | None
    error_message: str | None


class TracePage(BaseModel):
    items: list[TraceView]
    total: int


class ReviewPage(BaseModel):
    items: list[ReviewItemView]
    total: int

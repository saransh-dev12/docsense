"""Tools the agent may call. Each tool is read-only and takes validated, typed arguments.

* search_documents: hybrid retrieval over non-quarantined document chunks.
* query_invoices: a typed InvoiceFilter compiled to bound SQL parameters. The model never
  writes SQL.

Every row a tool returns is registered as evidence with a stable id; the final answer may cite only
those ids.
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from docsense.config import Settings
from docsense.extraction.invoice_model import ALLOWED_CURRENCIES
from docsense.llm.gateway import LLMGateway
from docsense.llm.types import ToolCall, ToolSpec
from docsense.models import Document
from docsense.qa.evidence import EvidenceItem
from docsense.retrieval.search import hybrid_search
from docsense.services.invoice_query import InvoiceFilter, query_invoices

DocTypeName = Literal["invoice", "menu", "policy", "sop", "other"]

SEARCH_DOCUMENTS = ToolSpec(
    name="search_documents",
    description=(
        "Search the text of uploaded documents (policies, SOPs, menus, invoice text). Use it for "
        "questions about what a document says. Returns short passages with evidence ids."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keywords or a question to search for."},
            "doc_type": {
                "type": "string",
                "enum": ["invoice", "menu", "policy", "sop", "other"],
                "description": "Restrict the search to one document type.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 8},
        },
        "required": ["query"],
    },
)

QUERY_INVOICES = ToolSpec(
    name="query_invoices",
    description=(
        "Look up invoices and total their amounts (grouped by currency). Totals count approved "
        "invoices unless a status is given. Use it for questions "
        "about "
        "spend, amounts, vendors, invoice dates or invoice counts. Dates are YYYY-MM-DD."
    ),
    parameters={
        "type": "object",
        "properties": {
            "vendor_contains": {"type": "string", "maxLength": 100},
            "status": {"type": "string", "enum": ["approved", "pending_review"]},
            "invoice_date_from": {"type": "string", "description": "YYYY-MM-DD"},
            "invoice_date_to": {"type": "string", "description": "YYYY-MM-DD"},
            "min_total": {"type": "number", "minimum": 0},
            "max_total": {"type": "number", "minimum": 0},
            "currency": {"type": "string", "enum": sorted(ALLOWED_CURRENCIES)},
            "limit": {"type": "integer", "minimum": 0, "maximum": 20},
        },
    },
)

TOOL_SPECS: list[ToolSpec] = [SEARCH_DOCUMENTS, QUERY_INVOICES]


class SearchDocumentsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=500)
    doc_type: DocTypeName | None = None
    limit: int = Field(default=5, ge=1, le=8)


class ToolFailure(Exception):
    """A tool call could not be run. The message is returned to the model, not to the user."""


@dataclass
class EvidenceRegistry:
    items: dict[str, EvidenceItem] = field(default_factory=dict)
    _query_count: int = 0

    def add(self, item: EvidenceItem) -> None:
        self.items.setdefault(item.id, item)

    def next_query_id(self) -> str:
        self._query_count += 1
        return f"query:{self._query_count}"


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    response: dict[str, Any]
    evidence_ids: list[str]
    error: str | None
    trace_ids: list[int]


def run_tool(
    call: ToolCall,
    *,
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    registry: EvidenceRegistry,
    question: str,
) -> ToolOutcome:
    try:
        if call.name == "search_documents":
            return _search_documents(call, session, gateway, settings, registry, question)
        if call.name == "query_invoices":
            return _query_invoices(call, session, registry)
        raise ToolFailure(f"unknown tool {call.name!r}")
    except ToolFailure as exc:
        return ToolOutcome(
            ok=False, response={"error": str(exc)}, evidence_ids=[], error=str(exc), trace_ids=[]
        )
    except ValidationError as exc:
        message = "invalid arguments: " + "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:3]
        )
        return ToolOutcome(
            ok=False, response={"error": message}, evidence_ids=[], error=message, trace_ids=[]
        )


def _validate[M: BaseModel](model: type[M], args: Mapping[str, Any]) -> M:
    return model.model_validate(dict(args))


def _search_documents(
    call: ToolCall,
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    registry: EvidenceRegistry,
    question: str,
) -> ToolOutcome:
    args = _validate(SearchDocumentsArgs, call.args)
    vectors, trace_id = gateway.embed([args.query], purpose="query", question=question)
    search = hybrid_search(
        session,
        query_text=args.query,
        query_vector=vectors[0],
        embedding_space=gateway.embedding_space,
        limit=args.limit,
        pool=settings.retrieval_candidates,
        doc_type=args.doc_type,
    )
    results: list[dict[str, Any]] = []
    evidence_ids: list[str] = []
    for candidate in search.candidates:
        evidence_id = f"chunk:{candidate.chunk_id}"
        registry.add(
            EvidenceItem(
                id=evidence_id,
                kind="chunk",
                document_id=candidate.document_id,
                document_title=candidate.document_title,
                section_title=candidate.section_title,
                text=candidate.text,
            )
        )
        evidence_ids.append(evidence_id)
        results.append(
            {
                "evidence_id": evidence_id,
                "document": candidate.document_title,
                "doc_type": candidate.doc_type,
                "section": candidate.section_title,
                "text": html.escape(candidate.text, quote=False),
            }
        )
    return ToolOutcome(
        ok=True,
        response={"results": results},
        evidence_ids=evidence_ids,
        error=None,
        trace_ids=[trace_id],
    )


def _query_invoices(call: ToolCall, session: Session, registry: EvidenceRegistry) -> ToolOutcome:
    filters = _validate(InvoiceFilter, call.args)
    result = query_invoices(session, filters)

    summary_id = registry.next_query_id()
    totals_text = (
        "; ".join(
            f"{total.currency or 'unknown currency'}: {total.count} invoice(s), total {total.total}"
            for total in result.totals
        )
        or "no matching invoices"
    )
    if result.excluded_pending:
        totals_text += f". Not included: {result.excluded_pending} invoice(s) still awaiting review"
    basis = f"{filters.status} invoices" if filters.status else "approved invoices only"
    registry.add(
        EvidenceItem(
            id=summary_id,
            kind="query",
            document_id=None,
            document_title=None,
            section_title=None,
            text=f"Invoice query totals by currency ({basis}): {totals_text}.",
        )
    )
    evidence_ids = [summary_id]

    titles = _document_titles(session, [row.document_id for row in result.rows])
    rows: list[dict[str, Any]] = []
    for row in result.rows:
        evidence_id = f"invoice:{row.invoice_id}"
        text = (
            f"Invoice {row.invoice_number or 'without number'} from "
            f"{row.vendor_name or 'unknown vendor'} dated {row.invoice_date or 'unknown date'}, "
            f"total {row.total or 'unknown'} {row.currency or ''}".rstrip()
            + f", status {row.status}."
        )
        registry.add(
            EvidenceItem(
                id=evidence_id,
                kind="invoice",
                document_id=row.document_id,
                document_title=titles.get(row.document_id),
                section_title=None,
                text=text,
            )
        )
        evidence_ids.append(evidence_id)
        rows.append({"evidence_id": evidence_id, "text": html.escape(text, quote=False)})

    response = {
        "summary_evidence_id": summary_id,
        "totals_by_currency": [
            {"currency": total.currency, "count": total.count, "total": total.total}
            for total in result.totals
        ],
        "rows": rows,
    }
    return ToolOutcome(
        ok=True, response=response, evidence_ids=evidence_ids, error=None, trace_ids=[]
    )


def _document_titles(session: Session, document_ids: list[int]) -> dict[int, str]:
    if not document_ids:
        return {}
    stmt = select(Document.id, Document.title).where(Document.id.in_(set(document_ids)))
    return {int(row.id): row.title for row in session.execute(stmt)}

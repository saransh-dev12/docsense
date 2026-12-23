"""Evidence items, citations, and the checks that stand between a model answer and the user."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from docsense.llm.gateway import LLMGateway, Traced
from docsense.llm.outputs import AnswerOutput

SNIPPET_CHARS = 400


@dataclass(frozen=True)
class EvidenceItem:
    """Something a model was shown and may cite. `id` is the only citation a model may emit."""

    id: str
    kind: Literal["chunk", "invoice", "query"]
    document_id: int | None
    document_title: str | None
    section_title: str | None
    text: str  # exactly what the model saw

    def to_citation(self) -> Citation:
        snippet = " ".join(self.text.split())[:SNIPPET_CHARS]
        return Citation(
            id=self.id,
            kind=self.kind,
            document_id=self.document_id,
            document_title=self.document_title,
            section_title=self.section_title,
            snippet=snippet,
        )


@dataclass(frozen=True)
class Citation:
    id: str
    kind: Literal["chunk", "invoice", "query"]
    document_id: int | None
    document_title: str | None
    section_title: str | None
    snippet: str


@dataclass(frozen=True)
class Verdict:
    status: Literal["answered", "refused"]
    answer: str | None
    citations: list[Citation]
    refusal_reason: str | None
    dropped_citation_ids: list[str]


REFUSAL_NO_EVIDENCE = "The documents do not contain enough evidence to answer this question."
REFUSAL_MODEL = "The retrieved documents do not answer this question."
REFUSAL_CITATIONS = (
    "The model's answer could not be linked to the retrieved evidence, so it was withheld."
)


def verify_citations(
    cited_ids: Iterable[str], evidence: Mapping[str, EvidenceItem]
) -> tuple[list[EvidenceItem], list[str]]:
    """Keep only citations that name evidence we actually provided; report the rest."""
    kept: list[EvidenceItem] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for cited in cited_ids:
        if cited in evidence and cited not in seen:
            kept.append(evidence[cited])
            seen.add(cited)
        elif cited not in seen:
            dropped.append(cited)
    return kept, dropped


def judge_output(
    traced: Traced[AnswerOutput],
    evidence: Mapping[str, EvidenceItem],
    *,
    gateway: LLMGateway,
) -> Verdict:
    """Turn a validated model answer into a verdict, recording the outcome on its trace row."""
    output = traced.value
    finish = gateway.finish
    if not output.answerable or not output.answer.strip():
        finish(traced.trace_id, outcome="refused", citations=[])
        return Verdict("refused", None, [], REFUSAL_MODEL, [])

    kept, dropped = verify_citations(output.citation_ids, evidence)
    if not kept:
        finish(traced.trace_id, outcome="citation_rejected", citations=dropped)
        return Verdict("refused", None, [], REFUSAL_CITATIONS, dropped)

    citations = [item.to_citation() for item in kept]
    finish(
        traced.trace_id,
        outcome="answered",
        citations=[item.id for item in kept],
        answer_preview=output.answer.strip(),
    )
    return Verdict("answered", output.answer.strip(), citations, None, dropped)

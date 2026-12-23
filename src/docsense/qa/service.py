"""Question answering: hybrid retrieval, a refusal gate, a grounded answer and citation checks."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from docsense.config import Settings
from docsense.llm.gateway import LLMGateway
from docsense.llm.outputs import AnswerOutput
from docsense.llm.prompts import SYSTEM_QA, evidence_block, question_block
from docsense.qa.evidence import REFUSAL_NO_EVIDENCE, EvidenceItem, Verdict, judge_output
from docsense.retrieval.search import SearchResult, hybrid_search

MAX_CONTEXT_CHUNKS = 6


@dataclass(frozen=True)
class QAResult:
    verdict: Verdict
    trace_ids: list[int]


def answer_question(
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    *,
    question: str,
    doc_type: str | None = None,
) -> QAResult:
    trace_ids: list[int] = []
    vectors, embed_trace = gateway.embed([question], purpose="query", question=question)
    trace_ids.append(embed_trace)

    search = hybrid_search(
        session,
        query_text=question,
        query_vector=vectors[0],
        embedding_space=gateway.embedding_space,
        limit=MAX_CONTEXT_CHUNKS,
        pool=settings.retrieval_candidates,
        doc_type=doc_type,
    )
    if not has_sufficient_evidence(search, min_similarity=settings.retrieval_min_similarity):
        trace_ids.append(
            gateway.record_local(
                kind="qa", task="qa", outcome="refused_no_evidence", question=question
            )
        )
        return QAResult(
            verdict=Verdict("refused", None, [], REFUSAL_NO_EVIDENCE, []),
            trace_ids=trace_ids,
        )

    evidence = {
        f"chunk:{candidate.chunk_id}": EvidenceItem(
            id=f"chunk:{candidate.chunk_id}",
            kind="chunk",
            document_id=candidate.document_id,
            document_title=candidate.document_title,
            section_title=candidate.section_title,
            text=candidate.text,
        )
        for candidate in search.candidates
    }
    user_prompt = build_user_prompt(question, evidence)
    traced = gateway.generate(
        kind="qa",
        task="qa",
        system=SYSTEM_QA,
        user=user_prompt,
        output_model=AnswerOutput,
        question=question,
    )
    trace_ids.append(traced.trace_id)
    return QAResult(verdict=judge_output(traced, evidence, gateway=gateway), trace_ids=trace_ids)


def has_sufficient_evidence(search: SearchResult, *, min_similarity: float) -> bool:
    """Cheap gate that runs before any generation call.

    Evidence counts as sufficient when a full-text term matched, or when the closest chunk is at
    least `min_similarity` cosine-similar. Either alone is a weak signal, which is why the model
    still has to answer from the evidence and cite it.
    """
    if not search.candidates:
        return False
    if search.fts_hits > 0:
        return True
    return search.best_similarity is not None and search.best_similarity >= min_similarity


def build_user_prompt(question: str, evidence: dict[str, EvidenceItem]) -> str:
    blocks = []
    for item in evidence.values():
        header = f"Document: {item.document_title or 'untitled'}"
        if item.section_title:
            header += f"\nSection: {item.section_title}"
        blocks.append(evidence_block(item.id, f"{header}\n{item.text}"))
    return "\n\n".join(blocks) + "\n\n" + question_block(question)

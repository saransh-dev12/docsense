"""Hybrid retrieval: pgvector cosine similarity and PostgreSQL full-text search, fused by RRF.

Reciprocal rank fusion scores a chunk by sum(1 / (k + rank)) over the legs that returned it, so it
needs
no score calibration between the two legs, which matters because cosine similarities and ts_rank
values are not comparable. Quarantined chunks and chunks embedded in a different embedding space are
excluded in SQL, so they can never reach a model.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from docsense.models import Chunk, Document

RRF_K = 60


@dataclass(frozen=True)
class Candidate:
    chunk_id: int
    document_id: int
    document_title: str
    doc_type: str
    section_title: str | None
    text: str
    similarity: float | None  # cosine similarity from the vector leg, when that leg returned it
    vector_rank: int | None
    fts_rank: int | None
    score: float


@dataclass(frozen=True)
class SearchResult:
    candidates: list[Candidate]
    best_similarity: float | None  # highest cosine similarity among vector-leg hits
    fts_hits: int


def hybrid_search(
    session: Session,
    *,
    query_text: str,
    query_vector: list[float],
    embedding_space: str,
    limit: int,
    pool: int,
    doc_type: str | None = None,
) -> SearchResult:
    filters = _filters(embedding_space=embedding_space, doc_type=doc_type)

    distance = Chunk.embedding.cosine_distance(query_vector)
    vector_stmt = (
        select(Chunk.id, distance.label("distance"))
        .join(Document, Document.id == Chunk.document_id)
        .where(*filters, Chunk.embedding.is_not(None))
        .order_by(distance, Chunk.id)
        .limit(pool)
    )
    vector_rows = [(int(row.id), float(row.distance)) for row in session.execute(vector_stmt)]

    or_query = keyword_or_query(query_text)
    fts_ids: list[int] = []
    if or_query is not None:
        ts_query = func.to_tsquery("english", or_query)
        ts_rank = func.ts_rank_cd(Chunk.tsv, ts_query)
        fts_stmt = (
            select(Chunk.id, ts_rank.label("rank"))
            .join(Document, Document.id == Chunk.document_id)
            .where(*filters, Chunk.tsv.bool_op("@@")(ts_query))
            .order_by(ts_rank.desc(), Chunk.id)
            .limit(pool)
        )
        fts_ids = [int(row.id) for row in session.execute(fts_stmt)]

    fused = fuse_rankings(
        vector_ids=[chunk_id for chunk_id, _ in vector_rows],
        fts_ids=fts_ids,
    )
    best_similarity = max((1.0 - d for _, d in vector_rows), default=None)
    distances = dict(vector_rows)
    vector_rank = {chunk_id: rank for rank, (chunk_id, _) in enumerate(vector_rows, start=1)}
    fts_rank = {chunk_id: rank for rank, chunk_id in enumerate(fts_ids, start=1)}

    top = fused[:limit]
    details = _load_details(session, [chunk_id for chunk_id, _ in top])
    candidates: list[Candidate] = []
    for chunk_id, score in top:
        detail = details.get(chunk_id)
        if detail is None:  # deleted between the two queries; skip rather than cite a ghost
            continue
        distance_value = distances.get(chunk_id)
        candidates.append(
            Candidate(
                chunk_id=chunk_id,
                document_id=detail.document_id,
                document_title=detail.document_title,
                doc_type=detail.doc_type,
                section_title=detail.section_title,
                text=detail.text,
                similarity=None if distance_value is None else round(1.0 - distance_value, 6),
                vector_rank=vector_rank.get(chunk_id),
                fts_rank=fts_rank.get(chunk_id),
                score=round(score, 6),
            )
        )
    return SearchResult(
        candidates=candidates, best_similarity=best_similarity, fts_hits=len(fts_ids)
    )


_TERM_RE = re.compile(r"[a-z0-9]+")


def keyword_or_query(text: str) -> str | None:
    """A tsquery that matches any term. websearch_to_tsquery would require every term to appear,
    so a question with one unusual word would find nothing; ranking does the rest.

    Only [a-z0-9] tokens survive, so the output is always valid tsquery syntax.
    """
    terms = list(dict.fromkeys(_TERM_RE.findall(text.lower())))[:32]
    return " | ".join(terms) if terms else None


def fuse_rankings(
    *, vector_ids: Iterable[int], fts_ids: Iterable[int], k: int = RRF_K
) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in (list(vector_ids), list(fts_ids)):
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


@dataclass(frozen=True)
class _Detail:
    document_id: int
    document_title: str
    doc_type: str
    section_title: str | None
    text: str


def _filters(*, embedding_space: str, doc_type: str | None) -> list[object]:
    conditions: list[object] = [
        Chunk.quarantined.is_(False),
        Chunk.embedding_space == embedding_space,
    ]
    if doc_type is not None:
        conditions.append(Document.doc_type == doc_type)
    return conditions


def _load_details(session: Session, chunk_ids: list[int]) -> dict[int, _Detail]:
    if not chunk_ids:
        return {}
    stmt = (
        select(
            Chunk.id,
            Chunk.document_id,
            Document.title,
            Document.doc_type,
            Chunk.section_title,
            Chunk.text,
        )
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(chunk_ids))
    )
    return {
        int(row.id): _Detail(
            document_id=int(row.document_id),
            document_title=row.title,
            doc_type=row.doc_type,
            section_title=row.section_title,
            text=row.text,
        )
        for row in session.execute(stmt)
    }

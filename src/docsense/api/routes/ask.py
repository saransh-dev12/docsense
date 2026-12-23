"""Question answering and the agent (public, rate-limited, bounded by the daily model budget)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from docsense.agent.service import run_agent
from docsense.api import schemas
from docsense.api.deps import GatewayDep, SessionDep, SettingsDep
from docsense.api.security import daily_quota, rate_limited
from docsense.qa.evidence import Verdict
from docsense.qa.service import answer_question

router = APIRouter(prefix="/api", tags=["questions"])


def _answer_fields(verdict: Verdict, trace_ids: list[int]) -> dict[str, object]:
    return {
        "status": verdict.status,
        "answer": verdict.answer,
        "citations": [
            schemas.CitationView(
                id=c.id,
                kind=c.kind,
                document_id=c.document_id,
                document_title=c.document_title,
                section_title=c.section_title,
                snippet=c.snippet,
            )
            for c in verdict.citations
        ],
        "refusal_reason": verdict.refusal_reason,
        "dropped_citation_ids": verdict.dropped_citation_ids,
        "trace_ids": trace_ids,
    }


@router.post(
    "/ask",
    response_model=schemas.AnswerResponse,
    dependencies=[Depends(rate_limited), Depends(daily_quota)],
)
def ask(
    body: schemas.AskRequest,
    session: SessionDep,
    gateway: GatewayDep,
    settings: SettingsDep,
) -> schemas.AnswerResponse:
    result = answer_question(
        session, gateway, settings, question=body.question, doc_type=body.doc_type
    )
    return schemas.AnswerResponse(**_answer_fields(result.verdict, result.trace_ids))


@router.post(
    "/agent",
    response_model=schemas.AgentResponse,
    dependencies=[Depends(rate_limited), Depends(daily_quota)],
)
def agent(
    body: schemas.AgentRequest,
    session: SessionDep,
    gateway: GatewayDep,
    settings: SettingsDep,
) -> schemas.AgentResponse:
    result = run_agent(session, gateway, settings, question=body.question)
    return schemas.AgentResponse(
        **_answer_fields(result.verdict, result.trace_ids),
        steps=[
            schemas.AgentStepView(
                tool=step.tool,
                args=step.args,
                ok=step.ok,
                evidence_ids=step.evidence_ids,
                error=step.error,
            )
            for step in result.steps
        ],
    )

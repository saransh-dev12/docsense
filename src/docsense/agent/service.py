"""The agent: a bounded function-calling loop, then a grounded, citation-checked answer.

Control flow is ours, not the model's:
1. The model may request tools for up to `agent_max_steps` turns. Each requested call is validated
   and executed here; unknown tools and invalid arguments are reported back as errors.
2. Once the model stops requesting tools, the collected tool results are the only evidence.
3. A separate structured-output call writes the answer. Its citations are checked against the
   evidence registry, exactly as in plain question answering.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from docsense.agent.tools import TOOL_SPECS, EvidenceRegistry, run_tool
from docsense.config import Settings
from docsense.llm.gateway import LLMGateway
from docsense.llm.outputs import AnswerOutput
from docsense.llm.prompts import (
    SYSTEM_AGENT_ANSWER,
    SYSTEM_AGENT_TOOL,
    escape_untrusted,
    evidence_block,
    question_block,
)
from docsense.llm.types import FunctionCallPart, FunctionResponsePart, Message, TextPart
from docsense.models import Invoice
from docsense.qa.evidence import REFUSAL_NO_EVIDENCE, EvidenceItem, Verdict, judge_output

MAX_VENDORS_IN_PROMPT = 100


@dataclass(frozen=True)
class AgentStep:
    tool: str
    args: dict[str, Any]
    ok: bool
    evidence_ids: list[str]
    error: str | None


@dataclass(frozen=True)
class AgentResult:
    verdict: Verdict
    steps: list[AgentStep]
    trace_ids: list[int]
    evidence_ids: list[str] = field(default_factory=list)


def run_agent(
    session: Session,
    gateway: LLMGateway,
    settings: Settings,
    *,
    question: str,
) -> AgentResult:
    trace_ids: list[int] = []
    steps: list[AgentStep] = []
    registry = EvidenceRegistry()
    messages: list[Message] = [
        Message(
            role="user",
            parts=[
                TextPart(text=question_block(question)),
                TextPart(text=known_vendors_block(_known_vendors(session))),
            ],
        )
    ]

    for _ in range(settings.agent_max_steps):
        turn, turn_trace = gateway.tool_turn(
            system=SYSTEM_AGENT_TOOL,
            messages=messages,
            tools=TOOL_SPECS,
            kind="agent_tool",
            task="agent_tool",
            question=question,
        )
        trace_ids.append(turn_trace)
        if not turn.calls:
            break
        messages.append(
            Message(
                role="model",
                parts=[FunctionCallPart(name=call.name, args=call.args) for call in turn.calls],
            )
        )
        responses: list[FunctionResponsePart] = []
        for call in turn.calls:
            outcome = run_tool(
                call,
                session=session,
                gateway=gateway,
                settings=settings,
                registry=registry,
                question=question,
            )
            trace_ids.extend(outcome.trace_ids)
            steps.append(
                AgentStep(
                    tool=call.name,
                    args=call.args,
                    ok=outcome.ok,
                    evidence_ids=outcome.evidence_ids,
                    error=outcome.error,
                )
            )
            responses.append(FunctionResponsePart(name=call.name, response=outcome.response))
        messages.append(Message(role="user", parts=list(responses)))

    evidence_ids = list(registry.items)
    if not evidence_ids:
        trace_ids.append(
            gateway.record_local(
                kind="agent_answer",
                task="agent_answer",
                outcome="refused_no_evidence",
                question=question,
            )
        )
        return AgentResult(
            verdict=Verdict("refused", None, [], REFUSAL_NO_EVIDENCE, []),
            steps=steps,
            trace_ids=trace_ids,
            evidence_ids=[],
        )

    traced = gateway.generate(
        kind="agent_answer",
        task="agent_answer",
        system=SYSTEM_AGENT_ANSWER,
        user=build_answer_prompt(question, registry.items),
        output_model=AnswerOutput,
        question=question,
    )
    trace_ids.append(traced.trace_id)
    verdict = judge_output(traced, registry.items, gateway=gateway)
    return AgentResult(verdict=verdict, steps=steps, trace_ids=trace_ids, evidence_ids=evidence_ids)


def known_vendors_block(vendors: list[str]) -> str:
    """Vendor names come from uploaded documents, so they are escaped like document text."""
    payload = escape_untrusted(json.dumps(vendors))
    return f"<known_vendors>\n{payload}\n</known_vendors>"


def build_answer_prompt(question: str, items: dict[str, EvidenceItem]) -> str:
    blocks = [
        evidence_block(item.id, f"Source kind: {item.kind}\n{item.text}") for item in items.values()
    ]
    return "\n\n".join(blocks) + "\n\n" + question_block(question)


def _known_vendors(session: Session) -> list[str]:
    stmt = (
        select(Invoice.vendor_name)
        .where(Invoice.vendor_name.is_not(None))
        .distinct()
        .order_by(Invoice.vendor_name)
        .limit(MAX_VENDORS_IN_PROMPT)
    )
    return [str(name) for name in session.scalars(stmt)]

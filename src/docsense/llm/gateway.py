"""The only way application code reaches a model.

The gateway
* reserves one unit of the daily call budget before every provider call (atomically, in its own
  transaction, so a rolled-back ingestion still counts the calls it paid for);
* validates structured output against a typed model;
* writes one trace row per provider call, with prompt version, tokens, latency and outcome,
  independently of the caller's transaction.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from docsense.config import EMBEDDING_DIM
from docsense.db import session_scope
from docsense.llm.prompts import PROMPT_VERSIONS, schema_of
from docsense.llm.provider import LLMProvider
from docsense.llm.types import (
    DailyCapExceeded,
    LLMError,
    LLMInvalidOutput,
    Message,
    ToolSpec,
    ToolTurn,
    Usage,
)
from docsense.models import LLMDailyUsage, LLMTrace

TraceKind = Literal["embed", "classify", "extract", "qa", "agent_tool", "agent_answer"]


@dataclass(frozen=True)
class Traced[T]:
    value: T
    trace_id: int


def _utc_today() -> date:
    return datetime.now(UTC).date()


class LLMGateway:
    def __init__(
        self,
        provider: LLMProvider,
        *,
        daily_cap: int,
        today: Callable[[], date] = _utc_today,
    ) -> None:
        self.provider = provider
        self._daily_cap = daily_cap
        self._today = today

    @property
    def provider_name(self) -> str:
        return self.provider.name

    @property
    def embedding_space(self) -> str:
        """Vectors are only comparable within one space; stored on every chunk."""
        return f"{self.provider.name}:{self.provider.embedding_model}:{EMBEDDING_DIM}"

    def record_local(
        self,
        *,
        kind: TraceKind,
        task: str,
        outcome: str,
        question: str | None = None,
        citations: list[str] | None = None,
        answer_preview: str | None = None,
    ) -> int:
        """Trace a request that ended without a model call (e.g. refused for lack of evidence)."""
        row = LLMTrace(
            kind=kind,
            provider=self.provider.name,
            model="none",
            prompt_version=PROMPT_VERSIONS[task],
            outcome=outcome,
            latency_ms=0,
            tool_calls=[],
            citations=citations or [],
            question=question[:500] if question else None,
            answer_preview=answer_preview[:600] if answer_preview else None,
        )
        with session_scope() as session:
            session.add(row)
            session.flush()
            return int(row.id)

    # -- public API -------------------------------------------------------------------------------

    def generate[T: BaseModel](
        self,
        *,
        kind: TraceKind,
        task: str,
        system: str,
        user: str,
        output_model: type[T],
        document_id: int | None = None,
        question: str | None = None,
    ) -> Traced[T]:
        started = time.perf_counter()
        self._reserve(kind=kind, task=task, document_id=document_id, question=question)
        try:
            text, usage = self.provider.generate_json(
                task=task,
                system=system,
                user=user,
                schema=schema_of(output_model),
            )
            value = output_model.model_validate_json(text)
        except (ValueError, LLMInvalidOutput) as exc:  # pydantic and json errors are ValueErrors
            trace_id = self._trace(
                kind=kind,
                task=task,
                outcome="invalid_output",
                started=started,
                error=f"output failed schema validation: {type(exc).__name__}",
                document_id=document_id,
                question=question,
            )
            raise LLMInvalidOutput(f"invalid structured output (trace {trace_id})") from None
        except LLMError as exc:
            self._trace(
                kind=kind,
                task=task,
                outcome="error",
                started=started,
                error=str(exc),
                document_id=document_id,
                question=question,
            )
            raise
        trace_id = self._trace(
            kind=kind,
            task=task,
            outcome="ok",
            started=started,
            usage=usage,
            document_id=document_id,
            question=question,
        )
        return Traced(value=value, trace_id=trace_id)

    def tool_turn(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        kind: TraceKind,
        task: str,
        question: str | None = None,
    ) -> tuple[ToolTurn, int]:
        started = time.perf_counter()
        self._reserve(kind=kind, task=task, document_id=None, question=question)
        try:
            turn = self.provider.tool_turn(system=system, messages=messages, tools=tools)
        except LLMError as exc:
            self._trace(
                kind=kind,
                task=task,
                outcome="error",
                started=started,
                error=str(exc),
                question=question,
            )
            raise
        calls = [{"name": call.name, "args": _clip_args(call.args)} for call in turn.calls]
        trace_id = self._trace(
            kind=kind,
            task=task,
            outcome="tool_calls" if turn.calls else "text",
            started=started,
            usage=turn.usage,
            tool_calls=calls,
            question=question,
        )
        return turn, trace_id

    def embed(
        self,
        texts: list[str],
        *,
        purpose: Literal["document", "query"],
        document_id: int | None = None,
        question: str | None = None,
    ) -> tuple[list[list[float]], int]:
        started = time.perf_counter()
        self._reserve(kind="embed", task="embed", document_id=document_id, question=question)
        try:
            vectors, usage = self.provider.embed(texts, purpose=purpose)
        except LLMError as exc:
            self._trace(
                kind="embed",
                task="embed",
                outcome="error",
                started=started,
                error=str(exc),
                document_id=document_id,
                question=question,
            )
            raise
        trace_id = self._trace(
            kind="embed",
            task="embed",
            outcome="ok",
            started=started,
            usage=usage,
            document_id=document_id,
            question=question,
        )
        return vectors, trace_id

    def finish(
        self,
        trace_id: int,
        *,
        outcome: str,
        citations: list[str] | None = None,
        answer_preview: str | None = None,
    ) -> None:
        """Set the business outcome (answered, refused, citation_rejected, ...) of a traced call."""
        values: dict[str, Any] = {"outcome": outcome}
        if citations is not None:
            values["citations"] = citations
        if answer_preview is not None:
            values["answer_preview"] = answer_preview[:600]
        with session_scope() as session:
            session.execute(update(LLMTrace).where(LLMTrace.id == trace_id).values(**values))

    # -- internals --------------------------------------------------------------------------------

    def _reserve(
        self,
        *,
        kind: TraceKind,
        task: str,
        document_id: int | None,
        question: str | None,
    ) -> None:
        """Atomically take one call from today's budget, or record the block and refuse."""
        allowed = False
        if self._daily_cap > 0:
            with session_scope() as session:
                stmt = (
                    pg_insert(LLMDailyUsage)
                    .values(day=self._today(), calls=1)
                    .on_conflict_do_update(
                        index_elements=[LLMDailyUsage.day],
                        set_={"calls": LLMDailyUsage.calls + 1},
                        where=LLMDailyUsage.calls < self._daily_cap,
                    )
                    .returning(LLMDailyUsage.calls)
                )
                allowed = session.execute(stmt).first() is not None
        if not allowed:
            self._trace(
                kind=kind,
                task=task,
                outcome="blocked_daily_cap",
                started=time.perf_counter(),
                error="daily LLM call cap reached",
                document_id=document_id,
                question=question,
            )
            raise DailyCapExceeded(self._daily_cap)

    def _trace(
        self,
        *,
        kind: TraceKind,
        task: str,
        outcome: str,
        started: float,
        usage: Usage | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        error: str | None = None,
        document_id: int | None = None,
        question: str | None = None,
    ) -> int:
        latency_ms = int((time.perf_counter() - started) * 1000)
        row = LLMTrace(
            kind=kind,
            provider=self.provider.name,
            model=self.provider.embedding_model
            if kind == "embed"
            else self.provider.generation_model,
            prompt_version=PROMPT_VERSIONS[task],
            outcome=outcome,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            cost_credits=usage.cost_credits if usage else None,
            latency_ms=latency_ms,
            tool_calls=tool_calls or [],
            citations=[],
            question=question[:500] if question else None,
            document_id=document_id,
            error_message=error[:300] if error else None,
        )
        with session_scope() as session:
            session.add(row)
            session.flush()
            return int(row.id)


def _clip_args(args: dict[str, Any]) -> dict[str, Any]:
    clipped: dict[str, Any] = {}
    for key, value in args.items():
        text = str(value)
        clipped[key] = text[:200]
    return clipped

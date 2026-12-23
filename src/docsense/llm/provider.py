"""The provider interface. Application code only ever talks to this, through LLMGateway."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from docsense.llm.types import Message, ToolSpec, ToolTurn, Usage


class LLMProvider(Protocol):
    name: str
    generation_model: str
    embedding_model: str

    def generate_json(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> tuple[str, Usage]:
        """Return one JSON document (as text) that conforms to `schema`.

        `task` names the calling use case (e.g. "qa"). Real backends ignore it; the fake backend
        uses it to choose its deterministic behaviour.
        """
        ...

    def tool_turn(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> ToolTurn:
        """One function-calling step: the model either requests tool calls or answers in text."""
        ...

    def embed(
        self,
        texts: list[str],
        *,
        purpose: Literal["document", "query"],
    ) -> tuple[list[list[float]], Usage]:
        """Embed a batch of texts. Each vector has exactly EMBEDDING_DIM components."""
        ...

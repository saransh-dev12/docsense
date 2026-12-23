"""Provider-neutral request/response types shared by the OpenRouter and fake backends."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


class LLMError(Exception):
    """Any failure from a model provider. `retryable` tells callers whether a retry could help."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class LLMUnavailable(LLMError):
    """The provider could not be reached, timed out, or refused the request."""


class LLMInvalidOutput(LLMError):
    """The provider answered, but not in the schema we asked for."""


class DailyCapExceeded(LLMError):
    """The configured number of provider calls for today has been used up."""

    def __init__(self, cap: int) -> None:
        super().__init__(f"daily LLM call cap of {cap} reached", retryable=False)
        self.cap = cap


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    # OpenRouter reports `usage.cost` per request; its docs call the unit "credits" (kept as given).
    cost_credits: float | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object)


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class FunctionCallPart:
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class FunctionResponsePart:
    name: str
    response: dict[str, Any]


Part = TextPart | FunctionCallPart | FunctionResponsePart


@dataclass(frozen=True)
class Message:
    role: Literal["user", "model"]
    parts: list[Part] = field(default_factory=list)


@dataclass(frozen=True)
class ToolTurn:
    calls: list[ToolCall]
    text: str
    usage: Usage

"""Live backend: OpenRouter's OpenAI-compatible API, serving Gemini models.

Endpoints used (documented at openrouter.ai/docs):
* POST {base}/chat/completions  structured output via response_format json_schema; function calling
  via tools / tool_choice; cost reported in the response's usage.cost.
* POST {base}/embeddings        float vectors; `dimensions` requests EMBEDDING_DIM components.

Limits of this backend, stated plainly:
* OpenRouter's embeddings reference does not say which models honour `dimensions`. A mismatch is
  detected here and raised, never stored; the first live run confirms it.
* The embeddings endpoint has no document/query task type here, so both sides are embedded alike.
* usage.cost is recorded as provided; OpenRouter's docs call the unit "credits".
Nothing in this module has been exercised against the live API in this repository. The tests use
an HTTP mock that follows the documented shapes.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import httpx

from docsense.config import EMBEDDING_DIM
from docsense.llm.types import (
    FunctionCallPart,
    FunctionResponsePart,
    LLMInvalidOutput,
    LLMUnavailable,
    Message,
    TextPart,
    ToolCall,
    ToolSpec,
    ToolTurn,
    Usage,
)

_RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
GENERATION_MAX_TOKENS = 1024
TOOL_TURN_MAX_TOKENS = 512


class OpenRouterProvider:
    name = "openrouter"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        chat_model: str,
        embedding_model: str,
        timeout_seconds: float,
        app_title: str = "docsense",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.generation_model = chat_model
        self.embedding_model = embedding_model
        self._base = base_url.rstrip("/")
        self._client = httpx.Client(
            timeout=timeout_seconds,
            transport=transport,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "X-OpenRouter-Title": app_title,
            },
        )

    # -- LLMProvider ------------------------------------------------------------------------------

    def generate_json(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> tuple[str, Usage]:
        body = {
            "model": self.generation_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": task, "strict": True, "schema": schema},
            },
            "temperature": 0,
            "max_tokens": GENERATION_MAX_TOKENS,
        }
        data = self._post("/chat/completions", body)
        message = _first_message(data)
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMInvalidOutput("the model returned no content")
        return content, _usage(data)

    def tool_turn(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> ToolTurn:
        body = {
            "model": self.generation_model,
            "messages": _to_openai_messages(system, messages),
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ],
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": TOOL_TURN_MAX_TOKENS,
        }
        data = self._post("/chat/completions", body)
        message = _first_message(data)
        calls = [_parse_tool_call(raw) for raw in (message.get("tool_calls") or [])]
        text = message.get("content") if isinstance(message.get("content"), str) else ""
        return ToolTurn(calls=calls, text=text, usage=_usage(data))

    def embed(
        self,
        texts: list[str],
        *,
        purpose: Literal["document", "query"],
    ) -> tuple[list[list[float]], Usage]:
        if not texts:
            return [], Usage()
        body = {
            "model": self.embedding_model,
            "input": texts,
            "dimensions": EMBEDDING_DIM,
            "encoding_format": "float",
        }
        data = self._post("/embeddings", body)
        items = data.get("data")
        if not isinstance(items, list) or len(items) != len(texts):
            raise LLMInvalidOutput("the embeddings response does not match the request")
        ordered = sorted(items, key=lambda item: int(item.get("index", 0)))
        vectors: list[list[float]] = []
        for item in ordered:
            vector = item.get("embedding")
            if not isinstance(vector, list) or not all(isinstance(v, int | float) for v in vector):
                raise LLMInvalidOutput("embeddings must be lists of numbers (float encoding)")
            vectors.append([float(v) for v in vector])
        sizes = sorted({len(vector) for vector in vectors})
        if sizes != [EMBEDDING_DIM]:
            raise LLMInvalidOutput(
                f"expected {EMBEDDING_DIM}-dimensional embeddings, received sizes {sizes}"
            )
        return vectors, _usage(data)

    # -- transport --------------------------------------------------------------------------------

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post(self._base + path, json=body)
        except httpx.TimeoutException:
            raise LLMUnavailable("OpenRouter request timed out", retryable=True) from None
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"transport error: {type(exc).__name__}", retryable=True) from None
        if response.status_code != 200:
            raise _status_error(response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise LLMInvalidOutput("OpenRouter returned a body that is not JSON") from None
        if not isinstance(data, dict):
            raise LLMInvalidOutput("OpenRouter returned an unexpected JSON shape")
        error = data.get("error")
        if isinstance(error, dict):
            # Some upstream failures arrive as HTTP 200 with an error object in the body.
            code = error.get("code")
            if isinstance(code, int):
                raise _status_error(code)
            raise LLMUnavailable("OpenRouter reported an upstream error", retryable=True)
        return data


def _status_error(status: int) -> LLMUnavailable:
    if status in (401, 403):
        return LLMUnavailable("OpenRouter rejected the API key", retryable=False)
    if status == 402:
        return LLMUnavailable("the OpenRouter account has no credit left", retryable=False)
    return LLMUnavailable(
        f"OpenRouter returned HTTP {status}", retryable=status in _RETRYABLE_STATUS
    )


def _first_message(data: dict[str, Any]) -> dict[str, Any]:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LLMInvalidOutput("the chat response has no choices")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise LLMInvalidOutput("the chat response has no message")
    return message


def _parse_tool_call(raw: Any) -> ToolCall:
    if not isinstance(raw, dict) or not isinstance(raw.get("function"), dict):
        raise LLMInvalidOutput("malformed tool call")
    function = raw["function"]
    name = function.get("name")
    arguments = function.get("arguments", "{}")
    if not isinstance(name, str) or not name:
        raise LLMInvalidOutput("tool call without a name")
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError:
        raise LLMInvalidOutput("tool call arguments are not valid JSON") from None
    if not isinstance(args, dict):
        raise LLMInvalidOutput("tool call arguments must be a JSON object")
    return ToolCall(name=name, args=args)


def _usage(data: dict[str, Any]) -> Usage:
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return Usage()
    cost = raw.get("cost")
    return Usage(
        input_tokens=_int_or_none(raw.get("prompt_tokens")),
        output_tokens=_int_or_none(raw.get("completion_tokens")),
        cost_credits=float(cost) if isinstance(cost, int | float) else None,
    )


def _int_or_none(value: Any) -> int | None:
    return int(value) if isinstance(value, int) else None


def _to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    pending_call_ids: list[str] = []
    next_id = 0
    for message in messages:
        if message.role == "model":
            texts = [p.text for p in message.parts if isinstance(p, TextPart)]
            entry: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
            calls = [p for p in message.parts if isinstance(p, FunctionCallPart)]
            if calls:
                pending_call_ids = []
                entry["tool_calls"] = []
                for call in calls:
                    next_id += 1
                    call_id = f"call_{next_id}"
                    pending_call_ids.append(call_id)
                    entry["tool_calls"].append(
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": json.dumps(call.args)},
                        }
                    )
            out.append(entry)
            continue
        responses = [p for p in message.parts if isinstance(p, FunctionResponsePart)]
        for response, call_id in zip(responses, pending_call_ids, strict=False):
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": json.dumps(response.response, default=str),
                }
            )
        pending_call_ids = []
        texts = [p.text for p in message.parts if isinstance(p, TextPart)]
        if texts:
            out.append({"role": "user", "content": "\n".join(texts)})
    return out

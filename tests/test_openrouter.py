"""The live backend against OpenRouter's documented request and response shapes, via an HTTP mock.

These tests do not prove the live API behaves this way. They pin what this code sends and how it
reads replies, and they make every error path explicit. The first live run is the real check.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from docsense.llm.openrouter import OpenRouterProvider
from docsense.llm.types import (
    FunctionCallPart,
    FunctionResponsePart,
    LLMInvalidOutput,
    LLMUnavailable,
    Message,
    TextPart,
    ToolCall,
    ToolSpec,
)

BASE = "https://openrouter.test/api/v1"
SEARCH = ToolSpec(
    name="search_documents",
    description="Search the library.",
    parameters={"type": "object", "properties": {"query": {"type": "string"}}},
)


def provider_with(handler: Any) -> OpenRouterProvider:
    return OpenRouterProvider(
        api_key="test-key",
        base_url=BASE,
        chat_model="google/gemini-test-chat",
        embedding_model="google/gemini-test-embed",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


def chat_reply(content: Any = None, *, tool_calls: list[dict] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 7, "cost": 0.00002},
    }


def test_generate_json_sends_strict_json_schema_and_reads_usage_and_cost() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["title"] = request.headers.get("X-OpenRouter-Title")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=chat_reply('{"answerable": true}'))

    text, usage = provider_with(handler).generate_json(
        task="qa", system="sys", user="usr", schema={"type": "object"}
    )

    assert text == '{"answerable": true}'
    assert seen["url"] == f"{BASE}/chat/completions"
    assert seen["auth"] == "Bearer test-key"
    assert seen["title"] == "docsense"
    body = seen["body"]
    assert body["model"] == "google/gemini-test-chat"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["name"] == "qa"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert usage.input_tokens == 120
    assert usage.output_tokens == 7
    assert usage.cost_credits == pytest.approx(0.00002)


def test_missing_usage_block_yields_empty_usage_rather_than_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    text, usage = provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})
    assert text == "{}"
    assert usage.input_tokens is None
    assert usage.cost_credits is None


def test_empty_model_content_is_invalid_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_reply(None))

    with pytest.raises(LLMInvalidOutput):
        provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})


def test_tool_turn_sends_tools_and_parses_calls() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json=chat_reply(
                None,
                tool_calls=[
                    {
                        "id": "call_abc",
                        "type": "function",
                        "function": {
                            "name": "search_documents",
                            "arguments": '{"query": "halloumi"}',
                        },
                    }
                ],
            ),
        )

    turn = provider_with(handler).tool_turn(
        system="sys",
        messages=[Message(role="user", parts=[TextPart(text="How much is halloumi?")])],
        tools=[SEARCH],
    )

    assert turn.calls == [ToolCall(name="search_documents", args={"query": "halloumi"})]
    assert turn.text == ""
    assert seen["body"]["tool_choice"] == "auto"
    assert seen["body"]["tools"][0]["type"] == "function"
    assert seen["body"]["tools"][0]["function"]["name"] == "search_documents"
    assert turn.usage.cost_credits == pytest.approx(0.00002)


def test_tool_results_are_replayed_with_matching_call_ids() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=chat_reply("done"))

    history = [
        Message(role="user", parts=[TextPart(text="question")]),
        Message(
            role="model",
            parts=[FunctionCallPart(name="search_documents", args={"query": "halloumi"})],
        ),
        Message(
            role="user",
            parts=[FunctionResponsePart(name="search_documents", response={"hits": 1})],
        ),
    ]
    provider_with(handler).tool_turn(system="sys", messages=history, tools=[SEARCH])

    messages = seen["body"]["messages"]
    assistant = next(m for m in messages if m["role"] == "assistant")
    tool = next(m for m in messages if m["role"] == "tool")
    assert assistant["tool_calls"][0]["function"]["name"] == "search_documents"
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"query": "halloumi"}
    assert tool["tool_call_id"] == assistant["tool_calls"][0]["id"]
    assert json.loads(tool["content"]) == {"hits": 1}


def test_embed_orders_vectors_by_index_and_requests_the_pinned_dimension() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2] * 768},
                    {"index": 0, "embedding": [0.1] * 768},
                ],
                "usage": {"prompt_tokens": 4, "cost": 0.0000006},
            },
        )

    vectors, usage = provider_with(handler).embed(["first", "second"], purpose="document")

    assert vectors[0][0] == pytest.approx(0.1)
    assert vectors[1][0] == pytest.approx(0.2)
    assert seen["body"]["dimensions"] == 768
    assert seen["body"]["encoding_format"] == "float"
    assert seen["body"]["input"] == ["first", "second"]
    assert usage.input_tokens == 4


def test_embed_rejects_a_vector_of_the_wrong_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]})

    with pytest.raises(LLMInvalidOutput, match="768-dimensional"):
        provider_with(handler).embed(["only"], purpose="query")


def test_embed_rejects_a_response_with_the_wrong_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 768}]})

    with pytest.raises(LLMInvalidOutput):
        provider_with(handler).embed(["a", "b"], purpose="query")


def test_embed_of_nothing_makes_no_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        calls.append(request)
        return httpx.Response(500)

    vectors, _ = provider_with(handler).embed([], purpose="document")
    assert vectors == []
    assert calls == []


@pytest.mark.parametrize(
    ("status", "retryable"),
    [
        (400, False),
        (401, False),
        (402, False),
        (403, False),
        (408, True),
        (429, True),
        (500, True),
        (503, True),
    ],
)
def test_http_errors_are_classified_for_retry(status: int, retryable: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "nope"}})

    with pytest.raises(LLMUnavailable) as raised:
        provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})
    assert raised.value.retryable is retryable


def test_a_rejected_key_never_retries_and_names_no_secret() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid key test-key"}})

    with pytest.raises(LLMUnavailable) as raised:
        provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})
    assert raised.value.retryable is False
    assert "test-key" not in str(raised.value)


def test_error_object_inside_an_ok_status_is_mapped_by_its_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"code": 429, "message": "rate limited"}})

    with pytest.raises(LLMUnavailable) as raised:
        provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})
    assert raised.value.retryable is True


def test_timeouts_and_transport_failures_are_retryable() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    for handler in (timeout, refused):
        with pytest.raises(LLMUnavailable) as raised:
            provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})
        assert raised.value.retryable is True


def test_a_body_that_is_not_json_is_invalid_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>gateway page</html>")

    with pytest.raises(LLMInvalidOutput):
        provider_with(handler).generate_json(task="qa", system="s", user="u", schema={})


def test_tool_arguments_that_are_not_json_are_invalid_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=chat_reply(
                None,
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "search_documents", "arguments": "{bad"},
                    }
                ],
            ),
        )

    with pytest.raises(LLMInvalidOutput):
        provider_with(handler).tool_turn(
            system="s", messages=[Message(role="user", parts=[TextPart(text="q")])], tools=[SEARCH]
        )

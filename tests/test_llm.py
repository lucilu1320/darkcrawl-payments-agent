"""ClaudeModel against a mock HTTP transport: the real request shape, errors and timeouts."""

import json
from typing import Any

import anthropic
import httpx2
import pytest
from anthropic import DefaultHttpxClient

from merchant_risk.agent import run_agent
from merchant_risk.config import Settings, Target
from merchant_risk.demo import demo_client
from merchant_risk.llm import ClaudeModel, ModelError, supports_fallback
from merchant_risk.tools import ToolExecutor

TARGET = Target.parse("shopwave.example", ["ShopWave"])


def _reply(n: int) -> dict[str, Any]:
    first = n == 1
    content = (
        [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "check_leak_sites",
                "input": {"query": "shopwave.example", "min_confidence": "medium"},
            },
        ]
        if first
        else [{"type": "text", "text": "done"}]
    )
    return {
        "id": f"msg_{n}",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": content,
        "stop_reason": "tool_use" if first else "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def _client(handler: Any) -> anthropic.Anthropic:
    transport = httpx2.MockTransport(handler)
    return anthropic.Anthropic(
        api_key="sk-test", max_retries=0, http_client=DefaultHttpxClient(transport=transport)
    )


def test_the_research_request_shape_on_the_wire() -> None:
    seen: list[tuple[dict[str, str], dict[str, Any]]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((dict(request.headers), json.loads(request.content)))
        return httpx2.Response(200, json=_reply(len(seen)))

    model = ClaudeModel("claude-sonnet-5-5", client=_client(handler), fallback=True)
    executor = ToolExecutor(client=demo_client(), target=TARGET, deadline=1e12)
    run = run_agent(model, executor, TARGET, Settings())
    assert run.stop == "finished" and run.tool_calls == 1
    headers, body = seen[0]
    assert headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert body["fallbacks"] == "default"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] for t in body["tools"])
    second = seen[1][1]["messages"][1]["content"]
    assert second[0]["type"] == "thinking"  # thinking blocks go back unchanged
    assert "request_timeout" not in body


def test_fallback_is_off_for_models_that_do_not_take_it() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append({"beta": request.headers.get("anthropic-beta"), **json.loads(request.content)})
        return httpx2.Response(200, json=_reply(2))

    ClaudeModel("claude-haiku-5-5", client=_client(handler), fallback=False).create(
        max_tokens=10, messages=[{"role": "user", "content": "hi"}]
    )
    assert "fallbacks" not in seen[0] and seen[0]["beta"] is None
    assert supports_fallback("claude-sonnet-5-5") and not supports_fallback("claude-haiku-5-5")


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(
            500, json={"type": "error", "error": {"type": "api_error", "message": "x"}}
        ),
        httpx2.Response(200, content=b"not json"),
        httpx2.Response(
            429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}}
        ),
    ],
)
def test_every_sdk_error_becomes_a_model_error(response: httpx2.Response) -> None:
    model = ClaudeModel("claude-sonnet-5-5", client=_client(lambda _: response))
    with pytest.raises(ModelError):
        model.create(max_tokens=10, messages=[{"role": "user", "content": "hi"}])


def test_a_request_timeout_is_applied_per_call() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        timeout = request.extensions.get("timeout", {})
        assert timeout.get("read") == pytest.approx(7.0)
        return httpx2.Response(200, json=_reply(2))

    ClaudeModel("claude-sonnet-5-5", client=_client(slow)).create(
        max_tokens=10, messages=[{"role": "user", "content": "hi"}], request_timeout=7.0
    )

"""ClaudeModel against a mock HTTP transport: the real request shape, errors and timeouts."""

import json
from typing import Any

import anthropic
import httpx2
import pytest
from anthropic import DefaultHttpxClient

from payments_agent.agent import run_agent
from payments_agent.config import Settings, Target
from payments_agent.demo import demo_client
from payments_agent.llm import ClaudeModel, ModelError, supports_fallback
from payments_agent.tools import ToolExecutor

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
    model = ClaudeModel(
        "claude-sonnet-5-5", client=_client(lambda _: response), sleep=lambda _: None
    )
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


def _flaky(statuses: list[int]) -> tuple[anthropic.Anthropic, list[int]]:
    sent: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(1)
        if len(sent) <= len(statuses):
            body = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
            return httpx2.Response(statuses[len(sent) - 1], json=body)
        return httpx2.Response(200, json=_reply(2))

    return _client(handler), sent


def test_one_overloaded_answer_is_retried_and_the_run_is_normal() -> None:
    client, sent = _flaky([529])
    slept: list[float] = []
    model = ClaudeModel("claude-sonnet-5-5", client=client, sleep=slept.append)
    executor = ToolExecutor(client=demo_client(), target=TARGET, deadline=1e12)
    run = run_agent(model, executor, TARGET, Settings())
    assert run.stop == "finished" and len(sent) == 2 and len(slept) == 1


@pytest.mark.parametrize("status", [429, 500, 503, 529])
def test_retryable_statuses_are_retried_twice_at_most(status: int) -> None:
    client, sent = _flaky([status] * 5)
    model = ClaudeModel("claude-sonnet-5-5", client=client, sleep=lambda _: None)
    with pytest.raises(ModelError):
        model.create(max_tokens=10, messages=[{"role": "user", "content": "hi"}])
    assert len(sent) == 3


def test_no_retry_when_the_time_left_is_too_short() -> None:
    client, sent = _flaky([529])
    model = ClaudeModel("claude-sonnet-5-5", client=client, sleep=lambda _: None)
    with pytest.raises(ModelError):
        model.create(
            max_tokens=10, messages=[{"role": "user", "content": "hi"}], request_timeout=1.0
        )
    assert len(sent) == 1


def test_a_bad_request_is_not_retried() -> None:
    client, sent = _flaky([400])
    model = ClaudeModel("claude-sonnet-5-5", client=client, sleep=lambda _: None)
    with pytest.raises(ModelError):
        model.create(max_tokens=10, messages=[{"role": "user", "content": "hi"}])
    assert len(sent) == 1


def test_thinking_is_sent_only_to_models_that_take_it() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=_reply(2))

    for name in ("claude-sonnet-5-5", "claude-3-legacy"):
        ClaudeModel(name, client=_client(handler)).create(
            max_tokens=10,
            messages=[{"role": "user", "content": "hi"}],
            thinking={"type": "adaptive"},
        )
    assert "thinking" in bodies[0] and "thinking" not in bodies[1]


def test_a_timeout_is_marked_as_one() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    model = ClaudeModel("claude-sonnet-5-5", client=_client(slow), sleep=lambda _: None)
    with pytest.raises(ModelError) as info:
        model.create(
            max_tokens=10, messages=[{"role": "user", "content": "hi"}], request_timeout=1.0
        )
    assert info.value.timed_out


def test_each_attempt_gets_its_own_timeout_within_the_overall_budget() -> None:
    now = [0.0]
    timeouts: list[float] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        if len(timeouts) == 1:
            now[0] += 120.0  # the first attempt used its whole per-attempt timeout
            raise httpx2.ReadTimeout("slow", request=request)
        return httpx2.Response(200, json=_reply(2))

    model = ClaudeModel(
        "claude-sonnet-5-5", client=_client(handler), sleep=lambda _: None, monotonic=lambda: now[0]
    )
    model.create(max_tokens=10, messages=[{"role": "user", "content": "hi"}], request_timeout=300.0)
    assert timeouts[0] == pytest.approx(120.0) and len(timeouts) == 2
    assert timeouts[1] == pytest.approx(120.0)


def test_the_baseline_turns_serialise_through_the_sdk() -> None:
    from payments_agent.baseline import baseline_calls, run_baseline

    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=_reply(2))

    model = ClaudeModel("claude-sonnet-5-5", client=_client(handler))
    executor = ToolExecutor(client=demo_client(), target=TARGET, deadline=1e12)
    baseline = run_baseline(executor, baseline_calls(TARGET))
    run_agent(model, executor, TARGET, Settings(), baseline=baseline)
    messages = seen[0]["messages"]
    assert messages[1]["content"][0]["type"] == "tool_use"
    assert messages[2]["content"][0]["type"] == "tool_result"

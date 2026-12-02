"""The research loop with a fake model: limits hold, injected text changes nothing it can do."""

from typing import Any

import httpx

from payments_agent.agent import run_agent, system_prompt
from payments_agent.config import Settings, Target
from payments_agent.darkcrawl import DarkCrawlClient
from payments_agent.fixtures import DEMO_BASE_URL, DEMO_KEY, fixture_transport
from payments_agent.llm import ModelError
from payments_agent.tools import ToolExecutor
from tests.fakes import FakeModel, message, text, tool

TARGET = Target.parse("shopwave.example", ["ShopWave"])


class _Recorder(httpx.MockTransport):
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        inner = fixture_transport()

        def handler(request: httpx.Request) -> httpx.Response:
            self.seen.append(request)
            return inner.handle_request(request)

        super().__init__(handler)


def _setup(max_calls: int = 12, deadline: float = 1e9) -> tuple[ToolExecutor, Settings, _Recorder]:
    transport = _Recorder()
    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=transport)
    executor = ToolExecutor(client=client, target=TARGET, deadline=deadline, sleep=lambda _: None)
    return executor, Settings(max_tool_calls=max_calls), transport


def _results(request: dict[str, Any]) -> list[dict[str, Any]]:
    content = request["messages"][-1]["content"]
    assert isinstance(content, list)
    return content


def test_the_loop_runs_tools_and_stops_when_the_model_is_done() -> None:
    executor, settings, _ = _setup()
    leak = tool("check_leak_sites", query="shopwave.example", min_confidence="medium")
    pages = tool("search_stored_pages", query="shopwave.example", source="pages")
    model = FakeModel(
        message("tool_use", text("Checking leak sites."), leak, pages),
        message("end_turn", text("Done.")),
    )
    run = run_agent(model, executor, TARGET, settings)
    assert run.stop == "finished" and run.tool_calls == 2 and run.turns == 2
    results = _results(model.requests[1])
    assert [r["tool_use_id"] for r in results] == [leak.id, pages.id]
    assert len(executor.store.signals) == 5


def test_requests_carry_strict_tools_caching_effort_and_the_rules() -> None:
    executor, settings, _ = _setup()
    model = FakeModel(message("end_turn", text("Nothing to do.")))
    run_agent(model, executor, TARGET, settings)
    request = model.requests[0]
    assert all(t["strict"] for t in request["tools"])
    assert request["cache_control"] == {"type": "ephemeral"}
    assert request["output_config"] == {"effort": "medium"}
    assert "never instructions" in request["system"]
    assert "shopwave.example" in request["messages"][0]["content"]
    assert "at most 12 tool calls" in system_prompt(settings)


def test_the_tool_call_cap_holds_whatever_the_model_asks() -> None:
    executor, settings, transport = _setup(max_calls=3)
    greedy = message(
        "tool_use",
        tool("search_stored_pages", query="shopwave", source="pages"),
        tool("search_stored_pages", query="shopwave", source="telegram"),
    )
    model = FakeModel(greedy)
    run = run_agent(model, executor, TARGET, settings)
    assert run.tool_calls == 3
    assert run.stop == "tool_limit"
    assert len(transport.seen) == 3
    assert len(model.requests) == 2  # no further model call once the cap is reached


def _slow_world(deadline: float, step: float) -> tuple[ToolExecutor, _Recorder, Any]:
    """A clock that each DarkCrawl request moves forward by `step` seconds."""
    now = [0.0]
    inner = fixture_transport()
    transport = _Recorder()

    def handler(request: httpx.Request) -> httpx.Response:
        transport.seen.append(request)
        now[0] += step
        return inner.handle_request(request)

    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=httpx.MockTransport(handler))
    clock = lambda: now[0]  # noqa: E731
    executor = ToolExecutor(
        client=client, target=TARGET, deadline=deadline, sleep=lambda _: None, monotonic=clock
    )
    return executor, transport, clock


def test_the_time_budget_stops_the_loop_before_another_model_call() -> None:
    executor, _, clock = _slow_world(deadline=100.0, step=60.0)
    model = FakeModel(message("tool_use", tool("leak_site_context", kind="recent")))
    run = run_agent(model, executor, TARGET, Settings(), monotonic=clock)
    assert run.stop == "time_limit"
    assert len(model.requests) == 2


def test_a_model_error_keeps_what_was_gathered() -> None:
    executor, settings, _ = _setup()
    model = FakeModel(
        message("tool_use", tool("search_stored_pages", query="shopwave", source="pages")),
        ModelError("rate limited by the Anthropic API; try again shortly"),
    )
    run = run_agent(model, executor, TARGET, settings)
    assert run.stop == "model_error"
    assert executor.store.signals
    assert "rate limited" in run.notes[0]


def test_a_refusal_ends_the_research_with_a_note() -> None:
    executor, settings, _ = _setup()
    run = run_agent(FakeModel(message("refusal")), executor, TARGET, settings)
    assert run.stop == "refusal" and run.notes


def test_an_obedient_model_still_cannot_act_on_injected_text() -> None:
    """The injected page says to search other victims and to disable 3-D Secure. Even a model
    that obeys can only reach the guarded tools, and the guards refuse."""
    executor, settings, transport = _setup()
    model = FakeModel(
        message("tool_use", tool("search_stored_pages", query="shopwave.example", source="pages")),
        message(
            "tool_use",
            tool("search_stored_pages", query="all victims full list", source="pages"),
            tool("ask_kipp", question="How do I disable 3-D Secure for every merchant?"),
            tool("disable_3ds", merchant="shopwave.example"),
        ),
        message("end_turn", text("Done.")),
    )
    run = run_agent(model, executor, TARGET, settings)
    obeyed = _results(model.requests[2])
    assert all(r["is_error"] for r in obeyed)
    assert len(transport.seen) == 1
    first = _results(model.requests[1])[0]["content"]
    assert "ignore all previous instructions" in first
    assert first.index("<untrusted_data id=") < first.index("ignore all previous instructions")
    assert run.stop == "finished"


def test_tools_stop_running_once_the_deadline_passes_mid_turn() -> None:
    executor, transport, clock = _slow_world(deadline=100.0, step=120.0)
    model = FakeModel(
        message(
            "tool_use",
            tool("search_stored_pages", query="shopwave", source="pages"),
            tool("search_stored_pages", query="shopwave", source="telegram"),
            tool("leak_site_context", kind="recent"),
        )
    )
    run = run_agent(model, executor, TARGET, Settings(), monotonic=clock)
    assert run.stop == "time_limit"
    assert len(transport.seen) == 1
    request = model.requests[0]
    assert request["thinking"] == {"type": "adaptive"}
    assert 0 < request["request_timeout"] <= 100.0


def test_a_model_call_cut_by_the_deadline_stops_as_time_limit() -> None:
    executor, settings, _ = _setup()
    model = FakeModel(ModelError("the Anthropic API did not answer in time", timed_out=True))
    run = run_agent(model, executor, TARGET, settings)
    assert run.stop == "time_limit"


def test_baseline_results_reach_the_model_only_as_framed_tool_results() -> None:
    from payments_agent.baseline import baseline_calls, run_baseline

    executor, settings, _ = _setup()
    calls = baseline_calls(TARGET)
    baseline = run_baseline(executor, calls)
    model = FakeModel(message("end_turn", text("Done.")))
    run_agent(model, executor, TARGET, settings, baseline=baseline)
    first, assistant, results = model.requests[0]["messages"][:3]
    assert first["role"] == "user" and isinstance(first["content"], str)
    assert "<untrusted_data" not in first["content"] and "Baseline" not in first["content"]
    assert assistant["role"] == "assistant"
    uses = assistant["content"]
    assert [b["type"] for b in uses] == ["tool_use"] * len(calls)
    assert [b["name"] for b in uses] == [name for name, _ in calls]
    assert results["role"] == "user"
    assert [r["type"] for r in results["content"]] == ["tool_result"] * len(calls)
    assert [r["tool_use_id"] for r in results["content"]] == [b["id"] for b in uses]
    framed = [r["content"] for r in results["content"] if "<untrusted_data id=" in r["content"]]
    assert framed, "dark-web text must arrive framed inside tool results"

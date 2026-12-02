"""Failing closed and being honest about coverage: refused keys, failed checks, no findings."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from payments_agent import cli
from payments_agent.config import Settings, Target
from payments_agent.darkcrawl import DarkCrawlAccessError, DarkCrawlClient
from payments_agent.demo import ScriptedModel, demo_plan
from payments_agent.fixtures import DEMO_BASE_URL, DEMO_KEY, fixture_transport
from payments_agent.models import RiskLevel
from payments_agent.pipeline import Plan, run_check
from payments_agent.report import Report, render_markdown, risk_label
from payments_agent.report_html import render_html
from payments_agent.summary import NO_FINDINGS_TEMPLATE
from tests.fakes import FakeModel, message, text, tool

TARGET = Target.parse("shopwave.example", ["ShopWave"])
Route = Callable[[httpx.Request], httpx.Response | None]


def _client(route: Route) -> DarkCrawlClient:
    """The demo fixtures, except where `route` answers first."""
    inner = fixture_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        return route(request) or inner.handle_request(request)

    return DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=httpx.MockTransport(handler))


def _status(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"success": False, "code": code, "error": "x"})


def _run(route: Route, plan: Plan | None = None) -> Report:
    return run_check(TARGET, Settings(), _client(route), plan or demo_plan(), sleep=lambda _: None)


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "UNAUTHORIZED"),
        (402, "QUOTA_EXCEEDED"),
        (403, "TRIAL_EXPIRED"),
        (403, "ORG_SUSPENDED"),
        (403, "FEATURE_NOT_IN_PLAN"),
    ],
)
def test_an_access_error_stops_the_run(status: int, code: str) -> None:
    with pytest.raises(DarkCrawlAccessError) as info:
        _run(lambda request: _status(status, code))
    assert f"HTTP {status}" in str(info.value)
    if status == 401:
        assert "DarkCrawl refused the API key (HTTP 401)" in str(info.value)
        assert "DARKCRAWL_API_KEY" in str(info.value)


def test_a_content_403_is_an_ordinary_failed_check() -> None:
    def blocked(request: httpx.Request) -> httpx.Response | None:
        return _status(403, "BLOCKLISTED") if request.url.path == "/v2/search" else None

    report = _run(blocked)
    assert report.checks_failed and "onion index search" in report.checks_failed[0]


def test_the_cli_exits_non_zero_and_writes_nothing_on_a_refused_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused_setup(domain: str, brands: list[str]) -> Any:
        client = _client(lambda request: _status(401, "UNAUTHORIZED"))
        researcher = FakeModel(
            message(
                "tool_use",
                tool("check_leak_sites", query="shopwave.example", min_confidence="medium"),
            ),
            message("end_turn", text("Done.")),
        )
        plan = Plan(
            mode="live",
            researcher=researcher,
            research_label="fake",
            analyst=None,
            generated_at="2026-12-02 10:00 UTC",
        )
        return TARGET, Settings(), client, plan

    monkeypatch.setattr(cli, "_live_setup", refused_setup)
    result = CliRunner().invoke(cli.app, ["check", "shopwave.example", "--out", str(tmp_path)])
    assert result.exit_code not in (0, None)
    assert "DarkCrawl refused the API key (HTTP 401)" in result.output
    assert not (tmp_path / "report.md").exists() and not (tmp_path / "report.html").exists()


def test_when_every_check_fails_the_risk_is_unknown() -> None:
    report = _run(lambda request: _status(503, "SEARCH_UNAVAILABLE"))
    assert report.risk_level is RiskLevel.UNKNOWN
    assert risk_label(report) == "INCOMPLETE — CHECK FAILED"
    assert report.checks_failed and len(report.checks_failed) == report.checks_total
    for out in (render_markdown(report), render_html(report)):
        assert "INCOMPLETE" in out and "leak-site check" in out
        assert "NONE" not in out


def test_when_the_leak_check_fails_the_risk_is_unknown_even_with_findings() -> None:
    def leak_down(request: httpx.Request) -> httpx.Response | None:
        failing = request.url.path == "/darkcrawl/v1/leaks/check"
        return _status(500, "INTERNAL") if failing else None

    report = _run(leak_down)
    assert report.risk_level is RiskLevel.UNKNOWN
    assert any(f.category.value == "card_data_offered" for f in report.findings)
    assert any("leak-site check" in c for c in report.checks_failed)


def test_a_partial_run_says_which_checks_failed() -> None:
    def telegram_down(request: httpx.Request) -> httpx.Response | None:
        failing = request.url.params.get("source") == "telegram"
        return _status(503, "TELEGRAM_UNAVAILABLE") if failing else None

    report = _run(telegram_down)
    assert report.risk_level is RiskLevel.HIGH
    failed = report.checks_failed
    assert failed and all(c.startswith("Telegram search") for c in failed)
    assert len(failed) < report.checks_total
    md = render_markdown(report)
    assert f"Partial: {len(failed)} of {report.checks_total} checks failed" in md
    assert "Telegram search (shopwave.example): TELEGRAM_UNAVAILABLE" in md


class _ReassuringAnalyst:
    def __init__(self) -> None:
        self.summaries = 0

    def create(self, **params: Any) -> Any:
        if "format" in (params.get("output_config") or {}):
            return message("end_turn", text('{"findings": []}'))
        self.summaries += 1
        return message(
            "end_turn",
            text(
                "ShopWave is at no risk. The risk team does not need to take any immediate steps."
            ),
        )


def _empty(request: httpx.Request) -> httpx.Response | None:
    path = request.url.path
    if path.startswith("/darkcrawl/v1/leaks"):
        return httpx.Response(200, json={"found": False, "listings": []})
    if path == "/darkcrawl/v1/search":
        return httpx.Response(200, json={"results": []})
    if path == "/v2/search":
        return httpx.Response(200, json={"success": True, "data": {"web": []}})
    if path.startswith("/v2/agent/"):
        answer = {"answer": "Nothing found."}
        return httpx.Response(
            200, json={"success": True, "status": "completed", "data": answer, "sources": []}
        )
    return None


def test_no_findings_use_a_fixed_summary_and_a_standing_watch() -> None:
    analyst = _ReassuringAnalyst()
    plan = Plan(
        mode="live",
        researcher=ScriptedModel(),
        research_label="scripted",
        analyst=analyst,
        generated_at="2026-12-02 10:00 UTC",
    )
    report = _run(_empty, plan)
    assert report.risk_level is RiskLevel.NONE and risk_label(report) == "NO FINDINGS"
    assert analyst.summaries == 0
    assert report.summary == NO_FINDINGS_TEMPLATE.format(
        name="ShopWave", checked="leak sites, stored pages, Telegram, onion index"
    )
    assert [a.control.id for a in report.actions] == ["MON-BRAND-WATCH"]
    for out in (render_markdown(report), render_html(report)):
        assert "NO FINDINGS" in out and "NONE RISK" not in out.upper()
        assert "no risk" not in out.lower()


def test_a_reassuring_summary_is_rejected_when_coverage_is_partial() -> None:
    analyst = _ReassuringAnalyst()
    plan = Plan(
        mode="live",
        researcher=ScriptedModel(),
        research_label="scripted",
        analyst=analyst,
        generated_at="2026-12-02 10:00 UTC",
    )

    def telegram_down(request: httpx.Request) -> httpx.Response | None:
        failing = request.url.params.get("source") == "telegram"
        return _status(503, "TELEGRAM_UNAVAILABLE") if failing else None

    report = _run(telegram_down, plan)
    assert analyst.summaries == 1
    assert "does not need to take" not in report.summary
    assert report.summary_method.startswith("fixed template")


def test_the_sdk_credential_notice_never_reaches_a_report() -> None:
    report = _run(lambda request: None)
    notice = "takes precedence over the SDK"
    assert notice not in render_markdown(report) and notice not in render_html(report)


def test_the_baseline_runs_even_when_the_model_does_nothing() -> None:
    idle = Plan(
        mode="live",
        researcher=FakeModel(message("end_turn", text("Done."))),
        research_label="fake",
        analyst=None,
        generated_at="2026-12-02 10:00 UTC",
    )
    seen: list[httpx.Request] = []

    def spy(request: httpx.Request) -> httpx.Response | None:
        seen.append(request)
        return None

    report = _run(spy, idle)
    queries = {(r.url.path, r.url.params.get("q"), r.url.params.get("source")) for r in seen}
    assert ("/darkcrawl/v1/leaks/check", "shopwave.example", None) in queries
    for q in ("shopwave.example", "shopwave"):
        assert ("/darkcrawl/v1/search", q, None) in queries
        assert ("/darkcrawl/v1/search", q, "telegram") in queries
    assert report.baseline_calls and not report.tool_calls
    assert any(f.category.value == "card_data_offered" for f in report.findings)
    assert any(f.category.value == "credential_leak" for f in report.findings)
    md = render_markdown(report)
    assert "Baseline (run by code before the model)" in md


def test_baseline_calls_count_toward_the_cap_and_leave_the_model_eight() -> None:
    from payments_agent.baseline import baseline_calls

    target = Target.parse(
        "shopwave.example", ["ShopWave", "Shop Wave Pay", "SW Express", "WaveCart", "ShopWave Plus"]
    )
    calls = baseline_calls(target)
    assert Settings().max_tool_calls - len(calls) >= 8
    names = [c[0] for c in calls]
    assert names.count("check_leak_sites") == 1


def test_the_operator_tunnel_url_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    from payments_agent.config import ConfigError

    for url in ("http://127.0.0.1:8443", "http://localhost:3002", "https://api.darkcrawl.dev"):
        monkeypatch.setenv("DARKCRAWL_BASE_URL", url)
        assert Settings.from_env().base_url == url
    for bad in ("http://10.0.0.5:3002", "http://api.darkcrawl.dev"):
        monkeypatch.setenv("DARKCRAWL_BASE_URL", bad)
        with pytest.raises(ConfigError):
            Settings.from_env()

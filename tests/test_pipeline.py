"""End to end: the demo pipeline, every rendered output, and the live wiring with a fake Claude."""

import io
import json
import re
from typing import Any

import httpx
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from rich.console import Console

from payments_agent.config import Settings, Target
from payments_agent.darkcrawl import DarkCrawlClient
from payments_agent.demo import ScriptedModel, demo_client, demo_plan
from payments_agent.fixtures import DEMO_BASE_URL, DEMO_KEY, fixture_transport, load_fixture
from payments_agent.models import Category, RiskLevel
from payments_agent.pipeline import Plan, run_check
from payments_agent.privacy import find_violations
from payments_agent.report import Report, render_markdown, visible_text
from payments_agent.report_html import render_html
from payments_agent.report_terminal import print_report
from tests.fakes import FakeModel, message, text, tool

TARGET = Target.parse("shopwave.example", ["ShopWave"])
SECRETS = (
    "4111",
    "5555 5555",
    "Spring2026",
    "Wave#4421",
    "priya.n@",
    "kavya",
    "mail.example",
    "98765",
    "ignore all previous",
    "SYSTEM NOTICE",
    "disabling 3-D Secure",
)
OTHER_VICTIMS = ("Example Victim One", "Sample Trading", "Placeholder Logistics", "Logistics")


def _demo_plan() -> Plan:
    return demo_plan()


def _rules_plan() -> Plan:
    """No model after research: the path a failed model call degrades to."""
    return Plan(
        mode="rules only",
        researcher=ScriptedModel(),
        research_label="scripted",
        analyst=None,
        generated_at="2026-12-01 09:00 UTC",
    )


def _run(client: DarkCrawlClient | None = None, plan: Plan | None = None) -> Report:
    return run_check(
        TARGET, Settings(), client or demo_client(), plan or _demo_plan(), sleep=lambda _: None
    )


def _outputs(report: Report) -> list[str]:
    buffer = io.StringIO()
    print_report(report, Console(file=buffer, width=120, color_system=None))
    return [render_markdown(report), visible_text(render_html(report)), buffer.getvalue()]


def test_the_demo_is_deterministic() -> None:
    assert _outputs(_run())[:2] == _outputs(_run())[:2]


def test_the_demo_report_has_every_class_and_a_high_risk() -> None:
    report = _run()
    assert report.risk_level is RiskLevel.HIGH
    assert {f.category for f in report.findings} == set(Category)
    assert report.stop_reason == "finished"
    assert len(report.baseline_calls) == 5 and len(report.tool_calls) == 4
    assert report.checks_total == 9 and report.checks_failed == ()


def test_every_action_cites_existing_findings() -> None:
    report = _run()
    ids = {f.id for f in report.findings}
    assert report.actions
    for action in report.actions:
        assert action.finding_ids and set(action.finding_ids) <= ids
    assert report.actions[0].control.urgency == "now"


def test_no_output_leaks_personal_data_other_victims_or_injected_text() -> None:
    for out in _outputs(_run()):
        assert find_violations(out) == []
        for needle in (*SECRETS, *OTHER_VICTIMS):
            assert needle not in out, needle


def test_html_is_self_contained_and_escaped() -> None:
    page = render_html(_run())
    assert "<script" not in page and "<link" not in page
    assert not re.search(r"""(?:src|href)\s*=""", page)
    assert page.startswith("<!doctype html>")


def _with_snippet(snippet: str) -> httpx.MockTransport:
    inner = fixture_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/darkcrawl/v1/search" and "telegram" not in str(request.url):
            body = load_fixture("search_pages_domain.json")
            for result in body["results"]:
                result["snippet"] = f"shopwave.example {snippet} cvv fresh"
                result["title"] = f"<b>{snippet[:40]}</b>"
            return httpx.Response(200, json=body)
        return inner.handle_request(request)

    return httpx.MockTransport(handler)


EMAIL = st.from_regex(r"[a-z]{3,10}@[a-z]{3,8}\.(?:com|in|example)", fullmatch=True)
CARD = st.sampled_from(
    ["4111 1111 1111 1111", "5555-5555-5555-4444", "378282246310005", "4111.1111.1111.1111"]
)
IBAN = st.sampled_from(["DE89 3704 0044 0532 0130 00", "GB29NWBK60161331926819"])
WORD_FORM = st.sampled_from(
    [
        "password {}",
        "pass {}",
        "{} is the password",
        "password - {}",
        "login admin / {}",
        "creds jdoe/{}",
    ]
)
PWD = st.from_regex(r"[A-Za-z]{3,8}[0-9!#]{1,4}[A-Za-z0-9]{0,4}", fullmatch=True)


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(EMAIL, CARD, PWD, IBAN, WORD_FORM)
def test_property_no_pii_reaches_any_output(
    email: str, card: str, password: str, iban: str, form: str
) -> None:
    snippet = (
        f"{email}:{password} card {card} password: {password} contact {email} "
        f"iban {iban} {form.format(password)}"
    )
    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=_with_snippet(snippet))
    for out in _outputs(_run(client)):
        assert find_violations(out) == []
        assert email not in out and card not in out and iban not in out
        assert password not in out


def test_a_loosely_matching_other_company_never_reaches_the_report() -> None:
    check = load_fixture("leaks_check.json")
    other = {
        **check["listings"][0],
        "victim": "ShopWave Logistics Holdings Ltd",
        "group": "kestrel-demo",
        "facts": {"website": [{"value": "wavelogistics.example", "source": "ransomlook"}]},
        "match": {"how": "similar", "confidence": "medium"},
    }
    check["listings"].append(other)
    inner = fixture_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/darkcrawl/v1/leaks/check":
            return httpx.Response(200, json=check)
        return inner.handle_request(request)

    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=httpx.MockTransport(handler))
    report = _run(client)
    assert sum(f.category is Category.RANSOMWARE_LISTING for f in report.findings) == 1
    for out in _outputs(report)[:2]:
        assert "Logistics" not in out and "wavelogistics" not in out


class _FakeAnalyst:
    """Classifies with schema-shaped JSON and writes a summary, like Claude would."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def create(self, **params: Any) -> Any:
        self.requests.append(params)
        if "format" in params.get("output_config", {}):
            ids = re.findall(r'<untrusted_data id="(S\d+)"', params["messages"][0]["content"])
            items = [
                {
                    "signal_id": i,
                    "category": "chatter",
                    "confidence": "low",
                    "description": "Talk about ShopWave.",
                }
                for i in ids[:-1]
            ]
            return message("end_turn", text(json.dumps({"findings": items})))
        return message("end_turn", text("ShopWave is at elevated risk; act on the listed items."))


def test_live_wiring_uses_claude_for_research_classification_and_summary() -> None:
    researcher = FakeModel(
        message(
            "tool_use",
            tool("check_leak_sites", query="shopwave.example", min_confidence="high"),
            tool("search_stored_pages", query="shopwave", source="pages"),
        ),
        message("end_turn", text("Done.")),
    )
    analyst = _FakeAnalyst()
    plan = Plan(
        mode="live",
        researcher=researcher,
        research_label="Claude (fake)",
        analyst=analyst,
        generated_at="2026-12-02 10:00 UTC",
    )
    report = _run(plan=plan)
    assert len(analyst.requests) == 2
    assert report.classification.startswith("Claude") and "rules" in report.classification
    assert report.summary_method.startswith("Claude, from the structured findings")
    assert report.summary.startswith("ShopWave is at elevated risk")
    listing = [f for f in report.findings if f.category is Category.RANSOMWARE_LISTING]
    assert len(listing) == 1 and "claim" in listing[0].description


class _CopyingAnalyst:
    """The worst case: a model that pastes the untrusted text into every field it writes."""

    def create(self, **params: Any) -> Any:
        content = params["messages"][0]["content"]
        if "format" in params.get("output_config", {}):
            blocks = re.findall(
                r'<untrusted_data id="(S\d+)"[^>]*>\n(.*?)</untrusted_data>', content, re.S
            )
            items = [
                {
                    "signal_id": i,
                    "category": "card_data_offered",
                    "confidence": "high",
                    "description": body,
                }
                for i, body in blocks
            ]
            return message("end_turn", text(json.dumps({"findings": items})))
        return message("end_turn", text(content))


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(EMAIL, CARD, PWD, IBAN, WORD_FORM)
def test_property_even_a_copying_model_cannot_leak(
    email: str, card: str, password: str, iban: str, form: str
) -> None:
    snippet = (
        f"{email}:{password} card {card} password: {password} contact {email} "
        f"iban {iban} {form.format(password)}"
    )
    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=_with_snippet(snippet))
    plan = Plan(
        mode="live",
        researcher=ScriptedModel(),
        research_label="scripted",
        analyst=_CopyingAnalyst(),
        generated_at="2026-12-02 10:00 UTC",
    )
    for out in _outputs(_run(client, plan)):
        assert find_violations(out) == []
        assert email not in out and card not in out and iban not in out
        assert password not in out


def test_news_style_probe_texts_need_review_and_never_reach_high_risk() -> None:
    probes = {
        "results": [
            {
                "captureId": "01KB7Z3Q9T4M2X8R6P1D5C0B01",
                "url": "",
                "title": "ShopWave review",
                "snippet": "shopwave.example gift cards available at 10% off, "
                "great customer support",
                "host": "",
                "fetchedAt": "2026-11-30T10:00:00+00:00",
            },
            {
                "captureId": "01KB7Z3Q9T4M2X8R6P1D5C0B02",
                "url": "",
                "title": "news",
                "snippet": "shopwave.example announced a database migration this weekend, "
                "customers may see downtime",
                "host": "",
                "fetchedAt": "2026-11-30T10:00:00+00:00",
            },
        ],
        "next": None,
        "truncated": False,
    }
    empty = {"found": False, "listings": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/darkcrawl/v1/search" and "telegram" not in str(request.url):
            return httpx.Response(200, json=probes)
        if request.url.path.startswith("/darkcrawl/v1/leaks"):
            return httpx.Response(200, json=empty)
        if request.url.path == "/v2/search":
            return httpx.Response(200, json={"success": True, "data": {"web": []}})
        if request.url.path == "/v2/agent":
            return httpx.Response(200, json={"success": True, "id": "01KJOB0000000000000000000A"})
        if request.url.path.startswith("/v2/agent/"):
            answer = {"answer": "Nothing about shopwave.example was found."}
            return httpx.Response(
                200, json={"success": True, "status": "completed", "data": answer, "sources": []}
            )
        return httpx.Response(200, json={"results": []})

    client = DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=httpx.MockTransport(handler))
    report = _run(client, _rules_plan())
    probe_findings = [
        f for f in report.findings if f.source_ref.startswith("capture 01KB7Z3Q9T4M2X8R6P1D5C0B")
    ]
    assert [f.category for f in probe_findings] == [Category.CARD_DATA_OFFERED, Category.CHATTER]
    assert probe_findings[0].confidence.value == "low" and probe_findings[0].review
    assert report.risk_level is RiskLevel.ELEVATED
    assert "needs human review" in render_markdown(report)


def test_analysis_calls_get_a_bounded_time_budget() -> None:
    from payments_agent.config import ANALYSIS_SECONDS

    analyst = _FakeAnalyst()
    plan = Plan(
        mode="live",
        researcher=FakeModel(message("end_turn", text("Done."))),
        research_label="Claude (fake)",
        analyst=analyst,
        generated_at="x",
    )
    _run(plan=plan)
    for request in analyst.requests:
        assert 0 < request["request_timeout"] <= ANALYSIS_SECONDS


def test_verify_first_actions_show_in_every_format() -> None:
    from dataclasses import replace as dc_replace

    report = _run(plan=_rules_plan())
    flagged = tuple(dc_replace(f, review=True) for f in report.findings)
    from payments_agent.controls import load_catalogue, plan_actions

    actions = tuple(plan_actions(flagged, load_catalogue()))
    review_report = dc_replace(report, findings=flagged, actions=actions)
    for out in _outputs(review_report):
        assert "verify first" in out.lower()


def test_run_check_reports_its_stages_in_order() -> None:
    stages: list[str] = []
    run_check(
        TARGET, Settings(), demo_client(), demo_plan(), sleep=lambda _: None, stage=stages.append
    )
    assert stages == [
        "Checking leak sites, stored pages and Telegram",
        "Following up with the agent",
        "Classifying findings",
        "Writing the summary",
    ]

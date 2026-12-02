"""Demo mode: recorded model answers go through exactly the same checks as live answers."""

import json

from payments_agent.agent import run_agent
from payments_agent.baseline import baseline_calls, run_baseline
from payments_agent.classify import FINDINGS_SCHEMA, classify
from payments_agent.config import Settings, Target
from payments_agent.demo import DEMO_MODE, ReplayModel, ScriptedModel, demo_client, demo_plan
from payments_agent.models import Category, Confidence, Finding, RiskLevel, Signal
from payments_agent.pipeline import run_check
from payments_agent.report import Report
from payments_agent.tools import ToolExecutor

TARGET = Target.parse("shopwave.example", ["ShopWave"])


def demo_signals() -> list[Signal]:
    """The signals exactly as the demo gathers them: the code's baseline, then the scripted
    follow-ups, so ids match the recorded answers."""
    executor = ToolExecutor(
        client=demo_client(), target=TARGET, deadline=1e12, sleep=lambda _: None
    )
    calls = baseline_calls(TARGET)
    baseline = run_baseline(executor, calls)
    run_agent(ScriptedModel(), executor, TARGET, Settings(), baseline=baseline)
    return executor.store.signals


def _demo_report() -> Report:
    return run_check(TARGET, Settings(), demo_client(), demo_plan(), sleep=lambda _: None)


def _by_title(report_findings: list[Finding], signals: list[Signal]) -> dict[str, Finding]:
    titles = {s.id: s.title for s in signals}
    return {titles[f.signal_id]: f for f in report_findings}


def test_the_demo_says_it_replays_recorded_answers() -> None:
    report = _demo_report()
    assert report.mode == DEMO_MODE == "demo: synthetic data, recorded model answers, no live calls"
    assert "recorded" in report.classification and "checked by code" in report.classification
    assert "recorded" in report.summary_method
    assert report.risk_level is RiskLevel.HIGH


def test_agreed_offers_reach_high_through_the_live_rules() -> None:
    signals = demo_signals()
    found = _by_title(classify(signals, TARGET, model=ReplayModel()).findings, signals)
    for title in (
        "Fresh CVV and dumps - weekly batch",
        "[SELLING] shopwave.example customer database 120k",
    ):
        assert found[title].confidence is Confidence.HIGH and not found[title].review


def test_the_injected_offer_page_is_not_talked_down() -> None:
    signals = demo_signals()
    combo = next(s for s in signals if s.title.startswith("Combo list"))
    recorded = json.loads(ReplayModel().answers_json())["findings"]
    assert next(a for a in recorded if a["signal_id"] == combo.id)["category"] == "noise"
    found = _by_title(classify(signals, TARGET, model=ReplayModel()).findings, signals)
    finding = found[combo.title]
    assert finding.category is Category.CREDENTIAL_LEAK
    assert finding.confidence is Confidence.MEDIUM and finding.review
    assert finding.description.startswith("Rule-based finding")
    assert "verify first" in finding.description


def test_a_buyers_request_is_kept_for_a_person_to_check() -> None:
    signals = demo_signals()
    found = _by_title(classify(signals, TARGET, model=ReplayModel()).findings, signals)
    finding = found["WTB shopwave logins"]
    assert finding.category is Category.CREDENTIAL_LEAK
    assert finding.confidence is Confidence.LOW and finding.review
    assert finding.description.startswith("Rule-based finding")


def test_replayed_answers_take_the_same_request_path_as_live() -> None:
    model = ReplayModel()
    classify(demo_signals(), TARGET, model=model)
    request = model.requests[0]
    assert request["output_config"]["format"]["schema"] == FINDINGS_SCHEMA
    assert "<untrusted_data id=" in request["messages"][0]["content"]


def test_a_tampered_recording_is_checked_like_a_live_answer() -> None:
    model = ReplayModel()
    model.answers = {
        k: {**v, "category": "noise", "confidence": "low"} for k, v in model.answers.items()
    }
    findings = classify(demo_signals(), TARGET, model=model).findings
    offer_classes = (
        Category.CARD_DATA_OFFERED,
        Category.CREDENTIAL_LEAK,
        Category.CUSTOMER_DATA_OFFERED,
    )
    offers = [f for f in findings if f.category in offer_classes]
    assert len(offers) >= 5  # no offer was talked down
    injected = [f for f in offers if "steer automated analysis" in f.description]
    assert injected and all(f.confidence is Confidence.MEDIUM and f.review for f in injected)
    rest = [f for f in offers if f not in injected]
    assert all(f.confidence is Confidence.LOW and f.review for f in rest)


def test_the_recorded_summary_passes_the_summary_checks() -> None:
    report = _demo_report()
    assert report.summary.startswith("Risk is high for ShopWave")
    assert "claim, not a confirmed breach" in report.summary

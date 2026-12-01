"""One check, end to end: research -> classify -> controls -> risk -> summary -> report."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from merchant_risk.agent import run_agent
from merchant_risk.classify import classify
from merchant_risk.config import ANALYSIS_SECONDS, Settings, Target
from merchant_risk.controls import load_catalogue, plan_actions
from merchant_risk.darkcrawl import DarkCrawlClient
from merchant_risk.llm import ModelClient
from merchant_risk.report import Report, RunFacts, build_report
from merchant_risk.risk import risk_level, risk_reason
from merchant_risk.summary import write_summary
from merchant_risk.tools import ToolExecutor

CLASSIFY_LABELS = {
    "model": "{who}, JSON-schema output, checked by code",
    "model+rules": "{who}, JSON-schema output, checked by code; rules for skipped signals",
    "rules": "deterministic keyword rules",
}
SUMMARY_LABELS = {
    "model": "{who}, from the structured findings only",
    "template": "fixed template from the structured findings",
}


@dataclass(frozen=True)
class Plan:
    """Who does what in this run. `analyst` classifies and summarises; None means the
    deterministic rules and template. In demo mode it replays recorded answers."""

    mode: str
    researcher: ModelClient
    research_label: str
    analyst: ModelClient | None
    generated_at: str
    analyst_label: str = "Claude"


def run_check(
    target: Target,
    settings: Settings,
    client: DarkCrawlClient,
    plan: Plan,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Report:
    executor = ToolExecutor(
        client=client,
        target=target,
        deadline=monotonic() + settings.max_seconds,
        sleep=sleep,
        monotonic=monotonic,
    )
    run = run_agent(plan.researcher, executor, target, settings, monotonic=monotonic)
    signals = executor.store.signals
    analysis_end = monotonic() + ANALYSIS_SECONDS  # its own budget, after research

    def time_left() -> float:
        return max(1.0, analysis_end - monotonic())

    result = classify(
        signals, target, model=plan.analyst, settings=settings, request_timeout=time_left()
    )
    catalogue = load_catalogue()
    actions = plan_actions(result.findings, catalogue)
    level = risk_level(result.findings)
    summary, how = write_summary(
        target,
        level,
        result.findings,
        actions,
        model=plan.analyst,
        settings=settings,
        request_timeout=time_left(),
    )
    dropped = (
        [f"{executor.store.dropped} result(s) beyond the signal limit were not kept."]
        if executor.store.dropped
        else []
    )
    facts = RunFacts(
        generated_at=plan.generated_at,
        mode=plan.mode,
        research=plan.research_label,
        classification=CLASSIFY_LABELS[result.method].format(who=plan.analyst_label),
        summary_method=SUMMARY_LABELS[how].format(who=plan.analyst_label),
        catalogue_version=catalogue.version,
        tool_calls=tuple(run.calls),
        stop_reason=run.stop,
        notes=tuple([*run.notes, *result.notes, *dropped]),
    )
    return build_report(
        target,
        run=facts,
        risk=level,
        risk_reason=risk_reason(result.findings),
        summary=summary,
        findings=tuple(result.findings),
        actions=tuple(actions),
        context=tuple(executor.context),
    )

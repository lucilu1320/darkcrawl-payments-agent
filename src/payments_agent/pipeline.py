"""One check, end to end: research -> classify -> controls -> risk -> summary -> report."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from payments_agent.agent import run_agent
from payments_agent.baseline import baseline_calls, describe_call, run_baseline
from payments_agent.classify import classify
from payments_agent.config import ANALYSIS_SECONDS, Settings, Target
from payments_agent.controls import Catalogue, load_catalogue, plan_actions
from payments_agent.coverage import coverage
from payments_agent.darkcrawl import DarkCrawlClient
from payments_agent.llm import ModelClient
from payments_agent.models import Action, Finding, RiskLevel
from payments_agent.report import Report, RunFacts, build_report
from payments_agent.risk import risk_level, risk_reason
from payments_agent.summary import write_summary
from payments_agent.tools import ToolExecutor

CLASSIFY_LABELS = {
    "model": "{who}, JSON-schema output, checked by code",
    "model+rules": "{who}, JSON-schema output, checked by code; rules for skipped signals",
    "rules": "deterministic keyword rules",
}
SUMMARY_LABELS = {
    "model": "{who}, from the structured findings only",
    "template": "fixed template, not the model",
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


def _actions(findings: list[Finding], level: RiskLevel, catalogue: Catalogue) -> list[Action]:
    """The catalogue's actions for the findings; with nothing found, the standing watch."""
    if level is RiskLevel.NONE:
        watch = catalogue.controls["MON-BRAND-WATCH"]
        return [Action(control=watch, finding_ids=(), urgency=watch.urgency)]
    return plan_actions(findings, catalogue)


def run_check(
    target: Target,
    settings: Settings,
    client: DarkCrawlClient,
    plan: Plan,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    stage: Callable[[str], None] | None = None,
) -> Report:
    """One check. Raises DarkCrawlAccessError (and writes nothing) when the key is refused.
    `stage` is told, in plain words, which step is running (for a progress display)."""
    say = stage or (lambda _: None)
    executor = ToolExecutor(
        client=client,
        target=target,
        deadline=monotonic() + settings.max_seconds,
        sleep=sleep,
        monotonic=monotonic,
    )
    say("Checking leak sites, stored pages and Telegram")
    baseline = run_baseline(executor, baseline_calls(target))
    say("Following up with the agent")
    run = run_agent(
        plan.researcher, executor, target, settings, monotonic=monotonic, baseline=baseline
    )
    cover = coverage(executor.checks)
    signals = executor.store.signals
    analysis_end = monotonic() + ANALYSIS_SECONDS  # its own budget, after research

    def time_left() -> float:
        return max(1.0, analysis_end - monotonic())

    say("Classifying findings")
    result = classify(
        signals, target, model=plan.analyst, settings=settings, request_timeout=time_left()
    )
    catalogue = load_catalogue()
    level = RiskLevel.UNKNOWN if cover.unknown else risk_level(result.findings)
    actions = _actions(result.findings, level, catalogue)
    say("Writing the summary")
    summary, how = write_summary(
        target,
        level,
        result.findings,
        actions,
        model=plan.analyst,
        settings=settings,
        request_timeout=time_left(),
        checked=cover.checked,
        failed=cover.failed,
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
        baseline_calls=tuple(describe_call(b.name, b.raw) for b in baseline),
        checks_total=cover.total,
        checks_failed=cover.failed,
    )
    reason = (
        "Not every check that decides the risk could run, so the risk level is unknown."
        if level is RiskLevel.UNKNOWN
        else risk_reason(result.findings)
    )
    return build_report(
        target,
        run=facts,
        risk=level,
        risk_reason=reason,
        summary=summary,
        findings=tuple(result.findings),
        actions=tuple(actions),
        context=tuple(executor.context),
    )

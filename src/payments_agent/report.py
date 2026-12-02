"""The report: one immutable object, rendered as Markdown here, as HTML in `report_html.py` and
for the terminal in `report_terminal.py`. Every free-text field is masked when the report is
built, and every rendered file passes the privacy gate before it is written."""

import html
import re
from dataclasses import dataclass, replace
from pathlib import Path

from payments_agent.branding import APP_TITLE, DATA_CREDIT
from payments_agent.classify import strip_foreign
from payments_agent.config import Target
from payments_agent.leakview import LEAK_GUIDANCE
from payments_agent.models import CATEGORY_LABELS, Action, Category, Finding, RiskLevel
from payments_agent.privacy import find_violations

URGENCY_LABELS = {"now": "Now", "this_week": "This week", "watch": "Watch"}
SAFETY_LINES = (
    "A ransomware listing is the group's claim, never a confirmed breach.",
    "Not found is not safe: it means DarkCrawl's data did not show the merchant.",
    "Enforced by code: emails are masked, and card numbers, CVVs, passwords, secret tokens, "
    "IBANs, phone and ID numbers are removed by pattern; a privacy gate refuses to write a "
    "report that still matches one.",
    "Enforced by code: other victims on leak sites are reduced to counts, a leak listing is "
    "kept only when its website, a domain match or its exact name ties it to this merchant "
    "(a name-only match needs human review), and other companies' domains are removed.",
    "Only instructed, not enforced: the model is told not to write personal names or street "
    "addresses, which no pattern can reliably catch.",
    "A finding the code could not confirm is marked 'needs human review': an unconfirmed offer "
    "is low confidence (elevated risk at most); a real offer whose model answer was steered "
    "by the page stays medium. An action resting only on such findings is marked 'verify "
    "first' and is never more urgent than this week.",
    "Actions come only from the versioned control catalogue; the model never chooses one.",
)


class PrivacyGateError(RuntimeError):
    """A rendered report still held personal data; it is not written."""


@dataclass(frozen=True)
class Report:
    merchant_name: str
    merchant_domain: str
    generated_at: str
    mode: str
    research: str
    classification: str
    summary_method: str
    catalogue_version: str
    risk_level: RiskLevel
    risk_reason: str
    summary: str
    findings: tuple[Finding, ...]
    actions: tuple[Action, ...]
    context: tuple[str, ...]
    tool_calls: tuple[str, ...]
    stop_reason: str
    notes: tuple[str, ...]
    baseline_calls: tuple[str, ...] = ()
    checks_total: int = 0
    checks_failed: tuple[str, ...] = ()

    @property
    def relevant(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.category is not Category.NOISE)

    @property
    def noise(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.category is Category.NOISE)


@dataclass(frozen=True)
class RunFacts:
    """How the run went: shown in the report's last section."""

    generated_at: str
    mode: str
    research: str
    classification: str
    summary_method: str
    catalogue_version: str
    tool_calls: tuple[str, ...]
    stop_reason: str
    notes: tuple[str, ...]
    baseline_calls: tuple[str, ...] = ()
    checks_total: int = 0
    checks_failed: tuple[str, ...] = ()


def build_report(
    target: Target,
    *,
    run: RunFacts,
    risk: RiskLevel,
    risk_reason: str,
    summary: str,
    findings: tuple[Finding, ...],
    actions: tuple[Action, ...],
    context: tuple[str, ...],
) -> Report:
    """A report whose free text is masked and holds no other company's domain."""

    def clean(value: str) -> str:
        return strip_foreign(value, target)

    return Report(
        merchant_name=target.display_name,
        merchant_domain=target.domain,
        generated_at=run.generated_at,
        mode=run.mode,
        research=run.research,
        classification=run.classification,
        summary_method=run.summary_method,
        catalogue_version=run.catalogue_version,
        risk_level=risk,
        risk_reason=clean(risk_reason),
        summary=clean(summary),
        findings=tuple(replace(f, description=clean(f.description)) for f in findings),
        actions=actions,
        context=tuple(clean(x) for x in context),
        tool_calls=tuple(clean(x) for x in run.tool_calls),
        stop_reason=run.stop_reason,
        notes=tuple(clean(x) for x in run.notes),
        baseline_calls=tuple(clean(x) for x in run.baseline_calls),
        checks_total=run.checks_total,
        checks_failed=tuple(clean(x) for x in run.checks_failed),
    )


def risk_label(report: Report) -> str:
    """`HIGH RISK`; `NO FINDINGS` (never "none risk"); `INCOMPLETE — CHECK FAILED` when the
    checks that decide the level did not run."""
    if report.risk_level is RiskLevel.UNKNOWN:
        return "INCOMPLETE — CHECK FAILED"
    if report.risk_level is RiskLevel.NONE:
        return "NO FINDINGS"
    return f"{report.risk_level.value.upper()} RISK"


def coverage_text(report: Report) -> str:
    """`Partial: 1 of 9 checks failed: Telegram search (shopwave): TELEGRAM_UNAVAILABLE.`"""
    if not report.checks_failed:
        return ""
    n, total = len(report.checks_failed), report.checks_total
    return f"Partial: {n} of {total} checks failed: {'; '.join(report.checks_failed)}."


REVIEW_TEXT = "needs human review"


def cited_text(action: Action) -> str:
    """The findings behind an action, or `standing watch` when nothing was found."""
    return ", ".join(action.finding_ids) or "standing watch"


def when_text(action: Action) -> str:
    """`Now`, or `This week, verify first` for an action resting only on findings to review."""
    label = URGENCY_LABELS[action.urgency or action.control.urgency]
    return f"{label}, verify first" if action.verify_first else label


def confidence_text(finding: Finding) -> str:
    """`high`, or `low, needs human review` for an offer the code could not confirm."""
    value = finding.confidence.value
    return f"{value}, {REVIEW_TEXT}" if finding.review else value


def date_text(finding: Finding) -> str:
    """`2026-11-29 (fetched)` or `2026-11-30 (posted)`: what the date is, not just a date."""
    return f"{finding.date} ({finding.date_kind})" if finding.date else "not stated"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _actions_md(report: Report) -> list[str]:
    if not report.actions:
        return ["No payment control is called for by these findings.", ""]
    lines = ["| # | When | Action | Effort | Impact | Because of |", "|---|---|---|---|---|---|"]
    for i, a in enumerate(report.actions, start=1):
        c = a.control
        lines.append(
            f"| {i} | {when_text(a)} | **{_cell(c.title)}** `{c.id}` | {c.effort} "
            f"| {c.impact} | {cited_text(a)} |"
        )
    lines += ["", "Why each action:", ""]
    lines += [
        f"{i}. **{a.control.title}.** {a.control.why}" for i, a in enumerate(report.actions, 1)
    ]
    return [*lines, ""]


def _findings_md(findings: tuple[Finding, ...]) -> list[str]:
    lines = [
        "| ID | Class | Confidence | Date | What was found | Source |",
        "|---|---|---|---|---|---|",
    ]
    for f in findings:
        lines.append(
            f"| {f.id} | {CATEGORY_LABELS[f.category]} | {confidence_text(f)} | "
            f"{date_text(f)} | {_cell(f.description)} | {_cell(f.source_ref)} |"
        )
    return [*lines, ""]


def render_markdown(report: Report) -> str:
    lines = [
        f"# {APP_TITLE}: {report.merchant_name} ({report.merchant_domain})",
        "",
        f"Generated {report.generated_at} · Mode: {report.mode} · "
        f"Control catalogue {report.catalogue_version}",
        "",
        *([f"**{coverage_text(report)}**", ""] if report.checks_failed else []),
        f"## Risk: {risk_label(report)}",
        "",
        report.risk_reason,
        "",
        report.summary,
        "",
        "## Prioritised actions",
        "",
        "Ordered by urgency, then impact, then effort. Each action cites the findings behind it.",
        "",
        *_actions_md(report),
        "## Findings",
        "",
        *(
            _findings_md(report.relevant)
            if report.relevant
            else ["Nothing relevant was found.", ""]
        ),
    ]
    if report.noise:
        lines += ["### Set aside as noise", "", *_findings_md(report.noise)]
    if report.context:  # shown only when there is leak-site context to show
        lines += [
            "## Leak-site context",
            "",
            *(f"- {x}" for x in report.context),
            "",
            f"> {LEAK_GUIDANCE}",
            "",
        ]
    lines += [
        "## How this report was made",
        "",
        f"- Baseline (run by code before the model): {len(report.baseline_calls)} call(s).",
        *(f"  - `{call}`" for call in report.baseline_calls),
        f"- Research: {report.research}; {len(report.tool_calls)} further tool call(s); "
        f"stopped: {report.stop_reason}.",
        *(f"  - `{call}`" for call in report.tool_calls),
        f"- Classification: {report.classification}.",
        f"- Summary: {report.summary_method}.",
        *(f"- {note}" for note in report.notes),
        *(f"- {line}" for line in SAFETY_LINES),
        "",
        f"_{DATA_CREDIT}._",
        "",
    ]
    return "\n".join(lines)


def visible_text(page: str) -> str:
    """What a reader of an HTML page sees: tags removed, entities decoded."""
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def privacy_gate(text: str, *, check: str | None = None) -> str:
    """Refuse to release a rendered report that still holds raw personal data. `check` is the
    text to scan when it differs from what is written (an HTML page's visible text)."""
    found = find_violations(text if check is None else check)
    if found:
        raise PrivacyGateError(f"report withheld: it still contains {', '.join(found)}")
    return text


def write_reports(report: Report, out_dir: Path) -> tuple[Path, Path]:
    from payments_agent.report_html import render_html

    out_dir.mkdir(parents=True, exist_ok=True)
    md_path, html_path = out_dir / "report.md", out_dir / "report.html"
    md = privacy_gate(render_markdown(report))
    page = render_html(report)
    page = privacy_gate(page, check=visible_text(page))
    md_path.write_text(md, encoding="utf-8")
    html_path.write_text(page, encoding="utf-8")
    return md_path, html_path

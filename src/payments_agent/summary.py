"""The one-paragraph summary. Claude writes it from the structured findings only (never from raw
dark-web text); the result is masked and checked, and a fixed template takes over if the call
fails or the text does not pass."""

import json
import re
from collections import Counter
from collections.abc import Sequence

from payments_agent.classify import strip_foreign
from payments_agent.config import ANALYSIS_SECONDS, Settings, Target
from payments_agent.llm import ModelClient, ModelError, text_of
from payments_agent.models import CATEGORY_LABELS, Action, Category, Finding, RiskLevel
from payments_agent.privacy import find_violations

SUMMARY_CHARS = 1200

SUMMARY_SYSTEM = """You write the summary paragraph of a merchant risk report for a payment \
gateway's risk team. Use only the facts in the JSON you are given; add nothing. Write one \
paragraph of at most 110 words in plain English: the risk level, what was found, and the two or \
three most urgent actions. A ransomware listing is a group's claim, not a confirmed breach. Do not \
name any person or any company other than the merchant, and include no links or personal data. \
No headings, no lists."""


def _facts(
    target: Target, level: RiskLevel, findings: Sequence[Finding], actions: Sequence[Action]
) -> str:
    payload = {
        "merchant": target.display_name,
        "domain": target.domain,
        "risk_level": level.value,
        "findings": [
            {
                "id": f.id,
                "category": f.category.value,
                "confidence": f.confidence.value,
                "needs_human_review": f.review,
                "date": f"{f.date} ({f.date_kind})" if f.date else "",
                "description": f.description,
            }
            for f in findings
            if f.category is not Category.NOISE
        ],
        "top_actions": [
            {
                "title": a.control.title,
                "urgency": a.urgency or a.control.urgency,
                "verify_first": a.verify_first,
            }
            for a in actions[:5]
        ],
    }
    return json.dumps(payload, indent=1)


NO_FINDINGS_TEMPLATE = (
    "No findings in DarkCrawl's data for {name} (checked: {checked}). Not found is not safe: it "
    "means DarkCrawl's data did not show the merchant."
)
INCOMPLETE_TEMPLATE = (
    "The check of {name} is incomplete: {failed}. The risk level could not be set; run the check "
    "again once these work. Not found is not safe."
)
# Reassurance a summary may not give when nothing was found or not every check ran.
_REASSURANCE_RE = re.compile(
    r"\b(?:no risk|not at risk|risk[- ]free|(?<!not )safe\b|nothing to worry|"
    r"(?:do|does|did) not need to (?:take|act|do)|no (?:immediate |further )?(?:steps|action)s?"
    r"(?: (?:is|are))?(?: needed| required| necessary| recommended)?\b|no steps)",
    re.IGNORECASE,
)


def reassures(text: str) -> bool:
    return _REASSURANCE_RE.search(text) is not None


def template_summary(
    target: Target, level: RiskLevel, findings: Sequence[Finding], actions: Sequence[Action]
) -> str:
    counted = Counter(f.category for f in findings if f.category is not Category.NOISE)
    if not counted:
        return (
            f"Risk level: {level.value}. DarkCrawl's data held nothing about {target.display_name} "
            "that calls for a payment control. Not found is not safe: it means the leak sites, "
            "pages and channels DarkCrawl tracks did not show it."
        )
    parts = [f"{n} {CATEGORY_LABELS[c].lower()}" for c, n in counted.most_common()]
    now = [a.control.title for a in actions if (a.urgency or a.control.urgency) == "now"][:3]
    now = [t[:1].lower() + t[1:] for t in now]
    claim = (
        " The ransomware listing is the group's claim, not a confirmed breach."
        if counted[Category.RANSOMWARE_LISTING]
        else ""
    )
    todo = f" Do now: {'; '.join(now)}." if now else ""
    review = sum(1 for f in findings if f.review)
    todo += f" {review} finding(s) need human review before acting on them." if review else ""
    return (
        f"Risk level: {level.value}. DarkCrawl's data holds {sum(counted.values())} relevant "
        f"finding(s) about {target.display_name}: {', '.join(parts)}.{claim}{todo}"
    )


def _usable(text: str, *, guarded: bool) -> bool:
    if not text.strip() or find_violations(text):
        return False
    return not (guarded and reassures(text))


def write_summary(
    target: Target,
    level: RiskLevel,
    findings: Sequence[Finding],
    actions: Sequence[Action],
    *,
    model: ModelClient | None = None,
    settings: Settings | None = None,
    request_timeout: float = ANALYSIS_SECONDS,
    checked: str = "",
    failed: tuple[str, ...] = (),
) -> tuple[str, str]:
    """The summary and how it was written (`model` or `template`).

    With nothing relevant found, or the risk unknown, the summary is a fixed template and the
    model is not asked. When only some checks ran, a model summary that reassures ("no risk",
    "does not need to take any steps") is refused and the template is used instead."""
    relevant = [f for f in findings if f.category is not Category.NOISE]
    if level is RiskLevel.UNKNOWN:
        failed_text = "; ".join(failed) or "the leak-site check did not run"
        return INCOMPLETE_TEMPLATE.format(name=target.display_name, failed=failed_text), "template"
    if not relevant:
        text = NO_FINDINGS_TEMPLATE.format(name=target.display_name, checked=checked or "none")
        return text, "template"
    fallback = template_summary(target, level, findings, actions)
    if model is None:
        return fallback, "template"
    try:
        response = model.create(
            max_tokens=4000,
            request_timeout=request_timeout,
            system=SUMMARY_SYSTEM,
            thinking={"type": "adaptive"},
            messages=[{"role": "user", "content": _facts(target, level, findings, actions)}],
            output_config={"effort": (settings or Settings()).effort},
        )
    except ModelError:
        return fallback, "template"
    if response.stop_reason in {"refusal", "max_tokens"}:
        return fallback, "template"
    text = strip_foreign(text_of(response), target)[:SUMMARY_CHARS]
    return (text, "model") if _usable(text, guarded=bool(failed)) else (fallback, "template")

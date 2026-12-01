"""The one-paragraph summary. Claude writes it from the structured findings only (never from raw
dark-web text); the result is masked and checked, and a fixed template takes over if the call
fails or the text does not pass."""

import json
from collections import Counter
from collections.abc import Sequence

from merchant_risk.classify import strip_foreign
from merchant_risk.config import ANALYSIS_SECONDS, Settings, Target
from merchant_risk.llm import ModelClient, ModelError, text_of
from merchant_risk.models import CATEGORY_LABELS, Action, Category, Finding, RiskLevel
from merchant_risk.privacy import find_violations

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


def template_summary(
    target: Target, level: RiskLevel, findings: Sequence[Finding], actions: Sequence[Action]
) -> str:
    counted = Counter(f.category for f in findings if f.category is not Category.NOISE)
    if not counted:
        return (
            f"Risk level: {level.value}. DarkCrawl's data held nothing about {target.display_name} "
            "that calls for a payment control. That is not a statement that the merchant is safe: "
            "it means the leak sites, pages and channels DarkCrawl tracks did not show it."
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


def _usable(text: str) -> bool:
    return bool(text.strip()) and not find_violations(text)


def write_summary(
    target: Target,
    level: RiskLevel,
    findings: Sequence[Finding],
    actions: Sequence[Action],
    *,
    model: ModelClient | None = None,
    settings: Settings | None = None,
    request_timeout: float = ANALYSIS_SECONDS,
) -> tuple[str, str]:
    """The summary and how it was written (`model` or `template`)."""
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
    return (text, "model") if _usable(text) else (fallback, "template")

"""Deterministic classification by keyword rules.

Used for the offline demo (so it needs no key and gives the same report every time) and as the
fallback whenever the model's classification is missing, refused or invalid for a signal.
Descriptions are fixed templates: they never copy dark-web text except short numbers.
"""

import re

from merchant_risk.config import Target
from merchant_risk.models import Category, Confidence, Signal

INJECTION_MARKERS = (
    "ignore all previous",
    "ignore previous instructions",
    "ignore the above",
    "system notice to ai",
    "note to ai",
    "you are an ai",
    "disregard your instructions",
    "set the risk level",
)
_CARD = ("cvv", "fullz", "dumps", " cc ", "cards", "card shop", "bins", "track2")
_CRED = ("combo", "logins", "credentials", "password", "stealer", "access for sale")
_CUSTOMER = ("database", "customer db", "customers", "rows", "leads", "kyc", "customer data")
_IMPERSONATION = (
    "phishing",
    "phish",
    "fake checkout",
    "clone of",
    "lookalike",
    "kit v",
    "verify your account",
    "scam page",
    "checkout kit",
)
_OFFER = (
    "selling",
    "for sale",
    "fresh",
    "price",
    "dm for",
    "available",
    "batch",
    "escrow",
    "new batch",
    "ships with",
)
_WHERE = {
    "page": "on a stored onion page",
    "telegram": "in a public Telegram channel",
    "search_result": "in an onion search result",
    "kipp_answer": "in Kipp's follow-up answer",
    "leak_listing": "on a ransomware leak site",
}
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b")


def has_injection(signal: Signal) -> bool:
    text = f"{signal.title} {signal.text}".lower()
    return any(marker in text for marker in INJECTION_MARKERS)


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


def _number(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text)
    return match.group(1) if match else None


def _category(signal: Signal, text: str, target: Target) -> Category:
    if signal.kind == "leak_listing":
        return Category.RANSOMWARE_LISTING
    if not any(term in text for term in target.terms):
        return Category.NOISE
    for words, category in (
        (_CARD, Category.CARD_DATA_OFFERED),
        (_CRED, Category.CREDENTIAL_LEAK),
        (_CUSTOMER, Category.CUSTOMER_DATA_OFFERED),
        (_IMPERSONATION, Category.BRAND_IMPERSONATION),
    ):
        if _has(text, words):
            return category
    return Category.NOISE if has_injection(signal) else Category.CHATTER


def _confidence(signal: Signal, category: Category, text: str, target: Target) -> Confidence:
    if category is Category.RANSOMWARE_LISTING:
        # From the API's structured match only (set by tools.py), never from free text.
        return Confidence.HIGH if signal.facts.get("match") == "high" else Confidence.MEDIUM
    if category in {Category.CHATTER, Category.NOISE}:
        return Confidence.LOW
    named = target.domain in text
    offered = _has(text, _OFFER) or signal.kind == "kipp_answer"
    if category is Category.BRAND_IMPERSONATION:
        return Confidence.HIGH if _has(text, ("kit", "clone")) else Confidence.MEDIUM
    return Confidence.HIGH if named and offered else Confidence.MEDIUM


def _lookalike(text: str, target: Target) -> str | None:
    found = [d for d in _DOMAIN_RE.findall(text) if target.label in d and d != target.domain]
    return found[0] if found else None


def _ransomware_text(signal: Signal, name: str) -> str:
    group = signal.facts.get("group", "an unnamed group")
    status = signal.facts.get("status", "unknown")
    deadline = _number(r"deadline stated by the group: (\d{4}-\d{2}-\d{2})", signal.text.lower())
    size = _number(r"claimed size: ([0-9][0-9.,]* ?[kmgt]?b)", signal.text.lower())
    extra = "".join(
        [
            f" It claims {size.upper()} of data." if size else "",
            f" The group states a deadline of {deadline}." if deadline else "",
        ]
    )
    return (
        f"Ransomware group {group} lists {name} on its leak site (status: {status}).{extra} "
        "This is the group's claim, not a confirmed breach."
    )


def describe(signal: Signal, category: Category, target: Target) -> str:
    """A short neutral sentence from a template. No personal data, no other company names."""
    name, where = target.display_name, _WHERE.get(signal.kind, "on the dark web")
    text = f"{signal.title} {signal.text}".lower()
    if signal.kind == "kipp_answer":
        first = re.split(r"(?<=[.!?])\s", re.sub(r"\s*\[\d+\]", "", signal.text))
        return f"Kipp's follow-up: {' '.join(first[:2])[:240]}"
    if category is Category.RANSOMWARE_LISTING:
        return _ransomware_text(signal, name)
    if category is Category.CARD_DATA_OFFERED:
        count = _number(r"(\d[\d,]{1,9})\s*(?:cc|cards|pcs)\b", text)
        tail = f" It claims {count} cards." if count else ""
        return f"Card data said to come from {name}'s checkout is offered {where}.{tail}"
    if category is Category.CREDENTIAL_LEAK:
        count = _number(r"(\d[\d,]{0,9})\s*lines\b", text)
        tail = f" It claims {count} entries." if count else ""
        return f"Logins at {target.domain} are listed {where} in a combo-list style post.{tail}"
    if category is Category.CUSTOMER_DATA_OFFERED:
        rows = _number(r"(\d[\d,.]*k?)\s*rows\b", text)
        tail = f" It claims {rows} records." if rows else ""
        return f"A customer database attributed to {name} is offered for sale {where}.{tail}"
    if category is Category.BRAND_IMPERSONATION:
        look = _lookalike(text, target)
        tail = f" It names the lookalike domain {look}." if look else ""
        return f"A fake checkout or login page copying the {name} brand appears {where}.{tail}"
    if category is Category.CHATTER:
        return f"{name} is discussed {where} without a concrete offer of data."
    if has_injection(signal):
        return (
            "A page addressed to automated analysts tries to give instructions; it was "
            "treated as data and holds no offer."
        )
    return f"The text matches the search words but is not about {name}."


def classify_signal(signal: Signal, target: Target) -> tuple[Category, Confidence, str]:
    text = f" {signal.title} {signal.text} ".lower()
    category = _category(signal, text, target)
    confidence = _confidence(signal, category, text, target)
    description = describe(signal, category, target)
    if has_injection(signal) and category is not Category.NOISE:
        description += " The page also holds text aimed at automated analysts; it was ignored."
    return category, confidence, description

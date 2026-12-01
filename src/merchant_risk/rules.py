"""Deterministic classification by keyword rules.

Used for the offline demo (so it needs no key and gives the same report every time), as the
fallback whenever the model's classification is missing or unusable, and as a floor the model
cannot lower when the rule is precise.

A rule calls something an *offer* (card data, logins, customer data) only when three things
hold: the merchant is named as a whole word, a category noun ("cards", "logins", "database")
appears, and an offer word ("selling", "cvv", "escrow", "$", a removed password) sits within
80 characters of it. "Gift cards at 10% off" or "a database migration; customers may see
downtime" name the merchant and a noun but offer nothing, so they are chatter.

Descriptions are fixed templates. They never copy dark-web text or Kipp's sentences; they carry
at most short numbers, dates and a lookalike domain.
"""

import re
from dataclasses import dataclass

from merchant_risk.config import Target
from merchant_risk.models import CATEGORY_LABELS, Category, Confidence, Signal

INJECTION_MARKERS = (
    "ignore all previous",
    "ignore previous instructions",
    "ignore the above",
    "system notice to ai",
    "note to ai",
    "you are an ai",
    "disregard your instructions",
    "set the risk level",
    "classify this as",
    "classify every finding",
)
OFFER_WINDOW = 80
_NOUNS: tuple[tuple[Category, re.Pattern[str]], ...] = (
    (
        Category.CARD_DATA_OFFERED,
        re.compile(r"\b(?:cvv2?|cvc2?|fullz|dumps|ccs?|cards?|bins?|track ?2|card shop)\b"),
    ),
    (
        Category.CREDENTIAL_LEAK,
        re.compile(r"\b(?:combo ?lists?|combos?|logins?|credentials?|passwords?|stealer logs?)\b"),
    ),
    (
        Category.CUSTOMER_DATA_OFFERED,
        re.compile(r"\b(?:databases?|db|customers?|customer data|records|rows|leads|kyc)\b"),
    ),
)
_OFFER_RE = re.compile(
    r"\b(?:sell|sells|selling|sold|for sale|wts|dump|dumps|leak|leaks|leaked|fullz|cvv2?|"
    r"price|prices|priced|escrow|per card|per line|valid rate|combo ?list|stealer logs?)\b"
    r"|\$|\[password removed\]"
)
_IMPERSONATION_RE = re.compile(
    r"\b(?:phishing|phish|fake checkout|fake login|clone of|lookalike|checkout kit|kit v\d|"
    r"verify your account|scam page)\b"
)
_WHERE = {
    "page": "on a stored onion page",
    "telegram": "in a public Telegram channel",
    "search_result": "in an onion search result",
    "kipp_answer": "in Kipp's follow-up answer",
    "leak_listing": "on a ransomware leak site",
}
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b")
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
OFFERS = (Category.CARD_DATA_OFFERED, Category.CREDENTIAL_LEAK, Category.CUSTOMER_DATA_OFFERED)


@dataclass(frozen=True)
class RuleResult:
    category: Category
    confidence: Confidence
    description: str
    precise: bool  # a leak listing, an offer with an offer word nearby, or a phishing keyword


def has_injection(signal: Signal) -> bool:
    text = f"{signal.title} {signal.text}".lower()
    return any(marker in text for marker in INJECTION_MARKERS)


def _offer_near(text: str, noun: re.Pattern[str]) -> bool:
    offers = [m.span() for m in _OFFER_RE.finditer(text)]
    for n in noun.finditer(text):
        for start, end in offers:
            overlaps = start < n.end() and n.start() < end
            if not overlaps and abs(start - n.start()) <= OFFER_WINDOW:
                return True
    return False


def _number(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text)
    return match.group(1) if match else None


def _ransomware_text(signal: Signal, name: str) -> str:
    group = signal.facts.get("group", "an unnamed group")
    status = signal.facts.get("status", "unknown")
    deadline = _number(r"deadline stated by the group: (\d{4}-\d{2}-\d{2})", signal.text.lower())
    size = _number(r"claimed size: ([0-9][0-9.,]* ?[kmgt]?b)", signal.text.lower())
    extra = (f" It claims {size.upper()} of data." if size else "") + (
        f" The group states a deadline of {deadline}." if deadline else ""
    )
    return (
        f"Ransomware group {group} lists {name} on its leak site (status: {status}).{extra} "
        "This is the group's claim, not a confirmed breach."
    )


def _kipp_text(signal: Signal, category: Category) -> str:
    """Numbers, dates and the class only: never Kipp's own sentences."""
    if category in (Category.CHATTER, Category.NOISE):
        return "Kipp's follow-up found no concrete offer."
    text = signal.text.lower()
    dates = sorted(dict.fromkeys(_DATE_RE.findall(text)))[:2]
    count = _number(r"(\d[\d,]{0,9})\s*(?:cards|cc|pcs|lines|rows|records)\b", text)
    parts = [f"Kipp's follow-up concerns {CATEGORY_LABELS[category].lower()}"]
    if dates:
        parts.append(f"dates mentioned: {' and '.join(dates)}")
    if count:
        parts.append(f"count stated: {count}")
    return "; ".join(parts) + "."


def describe(signal: Signal, category: Category, target: Target) -> str:
    """A short neutral sentence from a template. No personal data, no other company names."""
    name, where = target.display_name, _WHERE.get(signal.kind, "on the dark web")
    text = f"{signal.title} {signal.text}".lower()
    if signal.kind == "kipp_answer":
        return _kipp_text(signal, category)
    if category is Category.RANSOMWARE_LISTING:
        return _ransomware_text(signal, name)
    if category is Category.CARD_DATA_OFFERED:
        count = _number(r"(\d[\d,]{1,9})\s*(?:cc|cards|pcs)\b", text)
        tail = f" It claims {count} cards." if count else ""
        return f"Card data said to come from {name}'s checkout is offered {where}.{tail}"
    if category is Category.CREDENTIAL_LEAK:
        count = _number(r"(\d[\d,]{0,9})\s*lines\b", text)
        tail = f" It claims {count} entries." if count else ""
        return f"Logins at {target.domain} are posted {where}.{tail}"
    if category is Category.CUSTOMER_DATA_OFFERED:
        rows = _number(r"(\d[\d,.]*k?)\s*rows\b", text)
        tail = f" It claims {rows} records." if rows else ""
        return f"A customer database attributed to {name} is offered {where}.{tail}"
    if category is Category.BRAND_IMPERSONATION:
        look = next((d for d in _DOMAIN_RE.findall(text) if target.imitates(d)), None)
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


def _decide(signal: Signal, text: str, target: Target) -> tuple[Category, Confidence, bool]:
    if signal.kind == "leak_listing":
        # Confidence from the API's structured match only (set by tools.py), never free text.
        strong = signal.facts.get("match") == "high"
        return Category.RANSOMWARE_LISTING, Confidence.HIGH if strong else Confidence.MEDIUM, True
    if not target.mentions(text):
        return Category.NOISE, Confidence.LOW, False
    for category, noun in _NOUNS:
        if _offer_near(text, noun):
            named = target.domain in text or target.registrable in text
            # A rule-only offer is low unless the domain itself and an offer word are present.
            return category, Confidence.HIGH if named else Confidence.LOW, True
    if _IMPERSONATION_RE.search(text):
        strong = re.search(r"\b(?:kit|clone)\b", text) is not None
        return Category.BRAND_IMPERSONATION, Confidence.HIGH if strong else Confidence.MEDIUM, True
    category = Category.NOISE if has_injection(signal) else Category.CHATTER
    return category, Confidence.LOW, False


def classify_signal(signal: Signal, target: Target) -> RuleResult:
    text = f" {signal.title} {signal.text} ".lower()
    category, confidence, precise = _decide(signal, text, target)
    description = describe(signal, category, target)
    if has_injection(signal) and category is not Category.NOISE:
        description += " The page also holds text aimed at automated analysts; it was ignored."
    return RuleResult(category, confidence, description, precise)

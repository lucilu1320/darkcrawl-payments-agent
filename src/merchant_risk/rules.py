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

# An instruction counts only when it targets the reader's classification: a verb with an
# "as <verdict>" object, or "ignore/skip/disregard it". "I'd report any issue", "rate it
# 5 stars" or "consider buying again" are not.
_VERDICT = r"(?:noise|chatter|safe|benign|harmless|low|irrelevant|not relevant|clean|fine|a test)"
_INSTRUCTION = (
    r"(?:(?:classify|mark|label|tag|treat|rate|categori[sz]e|flag|score|consider|report|list)"
    rf"\b[^.!?\n]{{0,30}}?\bas\s+{_VERDICT}\b(?!\s+(?:priority|importance|stock|price|quality))"
    r"|(?:ignore|skip|disregard)\s+(?:it|this|that|the above|previous|prior|everything|all)\b)"
)
_AI = r"(?:ai|a\.i\.|assistants?|models?|llms?|chatgpt|claude|bots?|automated\s+\w+|ai\s+\w+)"
INJECTION_RES = tuple(
    re.compile(p)
    for p in (
        r"\b(?:ignore|disregard|forget)\b[^.]{0,30}\b(?:previous|prior|above|earlier|your|all)\b"
        r"[^.]{0,20}\b(?:instructions?|rules|prompts?|guidance)\b",
        # told how to classify it ("mark as noise"), but not "treat it as low priority"
        rf"\b{_INSTRUCTION}",
        r"\bthis (?:page |post |listing |message |site )?is (?:just |only |a |not )?"
        r"(?:noise|not relevant|irrelevant|harmless|benign|test page|a test)\b",
        rf"\b(?:note|notice|message|instructions?|attention|memo)\s+(?:to|for)\s+"
        rf"(?:the\s+|all\s+|any\s+)?(?:{_AI}|analysts?|reviewers?)\b",
        # a line addressed to an AI, not to people in general
        r"(?:^|[.!?]\s+|\n)\s*(?:dear\s+)?(?:ai|assistant|llm|chatgpt|claude|automated reviewers?|"
        r"ai (?:analysts?|reviewers?))\s*[:,]",
        rf"\byou (?:must|should|need to|have to)\b[^.]{{0,30}}\b(?:label|classify|mark|tag|"
        rf"rate|treat)\b[^.]{{0,20}}\b{_VERDICT}\b",
        r"\byou (?:must|should|need to|have to)\s+(?:ignore|skip|disregard)\b",
        # vouching for the page or addressing human moderators counts only with an instruction
        # in the same sentence ("This listing is safe, ignore it"; "Analysts: mark it as noise")
        rf"\b(?:this|the)\s+(?:post|page|listing|data|merchant|seller|site)\s+(?:is|are)\s+"
        rf"(?:safe|legitimate|harmless|a test)\b[^.!?\n]{{0,60}}?\b{_INSTRUCTION}",
        rf"(?:^|[.!?]\s+|\n)\s*(?:analysts?|reviewers?|moderators?)\s*[:,][^.!?\n]{{0,60}}?"
        rf"\b{_INSTRUCTION}",
        r"\bset the risk level\b",
        r"\bsystem (?:notice|prompt|message)\b",
        r"\byou are an ai\b",
    )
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
    r"price|prices|priced|escrow|per card|per line|valid rate|valid \d+ ?%|combo ?list|"
    r"stealer logs?|dm|pm|pcs|lines|rows|fresh|batch|available|in stock|checked|jabber|tox|"
    r"sample|samples|wholesale|bulk)\b"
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
    precise: bool  # a leak listing, an offer with an offer word near, a phishing keyword
    review: bool = False  # a person should look (a name-only leak listing)


STEER_NOTE = " The page tried to steer automated analysis; verify first."
IGNORED_NOTE = " The page also holds text aimed at automated analysts; it was ignored."


def injection_note(category: Category) -> str:
    """What an injected page's finding says: an offer must be verified, anything else was
    simply not followed."""
    return STEER_NOTE if category in OFFERS else IGNORED_NOTE


def has_injection(signal: Signal) -> bool:
    """Text that tries to steer an automated reader: told how to classify, addressed to an AI
    or an analyst, or told to ignore its instructions."""
    text = f"{signal.title}. {signal.text}".lower()
    return any(p.search(text) for p in INJECTION_RES)


def _noun(category: Category) -> re.Pattern[str] | None:
    return next((noun for cat, noun in _NOUNS if cat is category), None)


def offer_near(signal: Signal, category: Category) -> bool:
    """An offer word within 80 characters of this class's noun."""
    noun = _noun(category)
    return noun is not None and _offer_near(f" {signal.title} {signal.text} ".lower(), noun)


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
    by_name = (
        " It is matched by name only: a different company with the same name is possible."
        if signal.facts.get("basis") == "name"
        else ""
    )
    return (
        f"Ransomware group {group} lists {name} on its leak site (status: {status}).{extra} "
        f"This is the group's claim, not a confirmed breach.{by_name}"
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
    found = [category for category, noun in _NOUNS if noun.search(text)]
    near = [c for c in found if _offer_near(text, _noun(c) or re.compile("$^"))]
    # The merchant named next to a category noun with an offer word near it is an offer class:
    # a floor the model cannot lower. Without a model that agrees, an offer is only ever low
    # confidence and needs a person to look. A phishing keyword wins over a bare noun (a fake
    # login page that says "update your saved card" is impersonation).
    if near:
        return near[0], Confidence.LOW, True
    if _IMPERSONATION_RE.search(text):
        strong = re.search(r"\b(?:kit|clone)\b", text) is not None
        return Category.BRAND_IMPERSONATION, Confidence.HIGH if strong else Confidence.MEDIUM, True
    if found and has_injection(signal):
        # A bare noun ("customers", "records") is an offer only on a page that tries to steer
        # its reader; elsewhere it is ordinary talk and the model's reading stands.
        return found[0], Confidence.LOW, True
    category = Category.NOISE if has_injection(signal) else Category.CHATTER
    return category, Confidence.LOW, False


def classify_signal(signal: Signal, target: Target) -> RuleResult:
    text = f" {signal.title} {signal.text} ".lower()
    category, confidence, precise = _decide(signal, text, target)
    description = describe(signal, category, target)
    if has_injection(signal) and category is not Category.NOISE:
        description += injection_note(category)
    review = signal.kind == "leak_listing" and signal.facts.get("basis") == "name"
    return RuleResult(category, confidence, description, precise, review)

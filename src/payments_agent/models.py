"""Shared types: the fixed taxonomy, findings and the actions mapped from them."""

from dataclasses import dataclass, field
from enum import StrEnum


class Category(StrEnum):
    RANSOMWARE_LISTING = "ransomware_listing"
    CUSTOMER_DATA_OFFERED = "customer_data_offered"
    CARD_DATA_OFFERED = "card_data_offered"
    CREDENTIAL_LEAK = "credential_leak"
    BRAND_IMPERSONATION = "brand_impersonation"
    CHATTER = "chatter"
    NOISE = "noise"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class RiskLevel(StrEnum):
    UNKNOWN = "unknown"  # the checks that decide it did not run: never read as "none"
    NONE = "none"
    LOW = "low"
    ELEVATED = "elevated"
    HIGH = "high"


CATEGORY_LABELS: dict[Category, str] = {
    Category.RANSOMWARE_LISTING: "Ransomware leak-site listing (claim)",
    Category.CUSTOMER_DATA_OFFERED: "Customer data offered",
    Category.CARD_DATA_OFFERED: "Card data offered",
    Category.CREDENTIAL_LEAK: "Credential leak",
    Category.BRAND_IMPERSONATION: "Brand impersonation",
    Category.CHATTER: "Chatter",
    Category.NOISE: "Noise",
}


@dataclass(frozen=True)
class Signal:
    """One thing DarkCrawl returned that mentions the merchant. `text` is untrusted dark-web
    text, already masked and cut; `source_ref`, `date` and `date_kind` come from DarkCrawl's
    fields. `date_kind` says what the date is: `posted` (by the source) or `fetched` (when
    DarkCrawl stored its copy)."""

    id: str
    kind: str  # leak_listing | page | telegram | search_result | kipp_answer
    title: str
    text: str
    source_ref: str
    date: str
    date_kind: str = "fetched"
    facts: dict[str, str] = field(default_factory=dict)
    refs: tuple[str, ...] = ()  # capture ids and hosts it rests on, to match Kipp to a page


@dataclass(frozen=True)
class Check:
    """One DarkCrawl call the run made, and whether it worked."""

    kind: str  # leak | context | pages | telegram | index | kipp
    label: str  # "Telegram search (shopwave.example)"
    ok: bool
    detail: str = ""  # DarkCrawl's error code when it failed


@dataclass(frozen=True)
class Finding:
    id: str
    signal_id: str
    category: Category
    description: str
    confidence: Confidence
    source_ref: str
    date: str
    date_kind: str
    review: bool = False  # an offer the code could not confirm: a person should look


@dataclass(frozen=True)
class Control:
    id: str
    title: str
    why: str
    effort: str  # low | med | high
    urgency: str  # now | this_week | watch
    impact: str  # low | med | high


@dataclass(frozen=True)
class Action:
    control: Control
    finding_ids: tuple[str, ...]
    urgency: str = ""  # effective: "now" becomes "this_week" when every finding needs review
    verify_first: bool = False  # every finding behind it needs human review

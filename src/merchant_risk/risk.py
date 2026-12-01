"""The risk level, decided by code from the findings (never by the model).

| Level    | When                                                                          |
|----------|-------------------------------------------------------------------------------|
| high     | card data, logins or customer data offered with high or medium confidence     |
|          | (the model agreed and an offer word is near), or a ransomware listing that is |
|          | provably the merchant (every listing kept is)                                 |
| elevated | a low-confidence offer (needs human review), or brand impersonation           |
| low      | only chatter                                                                  |
| none     | nothing found, or only noise                                                  |
"""

from collections.abc import Sequence

from merchant_risk.models import Category, Confidence, Finding, RiskLevel

OFFERS = {
    Category.CARD_DATA_OFFERED,
    Category.CREDENTIAL_LEAK,
    Category.CUSTOMER_DATA_OFFERED,
}


def risk_level(findings: Sequence[Finding]) -> RiskLevel:
    strong = {Confidence.HIGH, Confidence.MEDIUM}
    if any(f.category in OFFERS and f.confidence in strong for f in findings) or any(
        f.category is Category.RANSOMWARE_LISTING for f in findings
    ):
        return RiskLevel.HIGH
    elevated = OFFERS | {Category.RANSOMWARE_LISTING, Category.BRAND_IMPERSONATION}
    if any(f.category in elevated for f in findings):
        return RiskLevel.ELEVATED
    if any(f.category is Category.CHATTER for f in findings):
        return RiskLevel.LOW
    return RiskLevel.NONE


def risk_reason(findings: Sequence[Finding]) -> str:
    """One line naming what drove the level, from the categories present."""
    present = [c for c in Category if any(f.category is c for f in findings)]
    phrases = {
        Category.RANSOMWARE_LISTING: "a ransomware group's leak-site claim",
        Category.CARD_DATA_OFFERED: "card data offered for sale",
        Category.CREDENTIAL_LEAK: "logins at the domain in circulation",
        Category.CUSTOMER_DATA_OFFERED: "customer records offered",
        Category.BRAND_IMPERSONATION: "fake checkout or login pages",
        Category.CHATTER: "talk without a concrete offer",
    }
    parts = [phrases[c] for c in present if c in phrases]
    if not parts:
        return "Nothing about this merchant was found in DarkCrawl's data (not found is not safe)."
    return (
        "Driven by "
        + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0])
        + "."
    )

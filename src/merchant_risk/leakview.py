"""Leak-library answers reduced to what the report may say.

Only the merchant asked about may be named. A listing of any other victim is reduced to a count
per group; its victim name never leaves this module.
"""

import re
from collections import Counter
from collections.abc import Iterable

from merchant_risk.config import Target
from merchant_risk.darkcrawl import LeakListing
from merchant_risk.signals import clean_untrusted, date_only

_WORDS_RE = re.compile(r"[^a-z0-9]+")


def _normal(text: str) -> str:
    return " ".join(_WORDS_RE.split(text.lower())).strip()


def listing_names_merchant(listing: LeakListing, target: Target) -> bool:
    """True when the listing's website fact is the merchant's domain, or its published victim
    name is the domain or contains the merchant's name as whole words."""
    if listing.anonymous:
        return False
    websites = {
        (f.value or "").lower().removeprefix("www.") for f in listing.facts.get("website", [])
    }
    if target.domain in websites or listing.victim.lower().strip() == target.domain:
        return True
    victim = f" {_normal(listing.victim)} "
    return any(f" {_normal(term)} " in victim for term in (target.label, *target.brands) if term)


def group_name(listing: LeakListing) -> str:
    return clean_untrusted(listing.group, 48) or "unnamed group"


def group_activity(listings: Iterable[LeakListing]) -> list[str]:
    """`umbra-demo: 3 listing(s) in the last 7 days`, busiest first. No victim names."""
    counts = Counter(group_name(x) for x in listings)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [f"{group}: {n} listing(s) posted in the last 7 days" for group, n in ordered]


def listing_signal_text(listing: LeakListing) -> str:
    """Structured facts of the merchant's listing as plain text, without the victim name."""
    match = listing.match
    how = (
        f"matched by {match.how}, {match.confidence} confidence" if match else "matched by website"
    )
    parts = [
        f"Group {group_name(listing)} lists a victim matching the merchant ({how}).",
        f"Status on the board: {listing.status}.",
    ]
    for label, name in (
        ("Claimed size", "claimedSize"),
        ("Sector", "sector"),
        ("Country", "country"),
    ):
        value = listing.fact(name)
        if value:
            parts.append(f"{label}: {value}.")
    deadline = date_only(listing.fact("deadline"))
    if deadline:
        parts.append(f"Deadline stated by the group: {deadline}.")
    parts.extend(f"Note: {note}." for note in listing.notes[:4])
    parts.append(
        f"This is an {listing.claim or 'unverified threat-actor claim'}, not a confirmed breach."
    )
    return " ".join(parts)

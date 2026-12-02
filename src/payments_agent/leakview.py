"""Leak-library answers reduced to what the report may say.

Only the merchant asked about may be named. A listing of any other victim is reduced to a count
per group; its victim name never leaves this module.
"""

import re
from collections import Counter
from collections.abc import Iterable

from payments_agent.config import MIN_LABEL, Target, host_of
from payments_agent.darkcrawl import LeakListing
from payments_agent.signals import clean_untrusted, date_only

_WORDS_RE = re.compile(r"[^a-z0-9]+")


def _normal(text: str) -> str:
    return " ".join(_WORDS_RE.split(text.lower())).strip()


_LEGAL_FORMS = {
    "inc",
    "ltd",
    "llc",
    "llp",
    "plc",
    "pvt",
    "private",
    "limited",
    "corp",
    "co",
    "company",
    "gmbh",
    "ag",
    "sa",
    "bv",
    "pty",
    "the",
}
STRONG_MATCHES = {"high", "medium"}

LEAK_GUIDANCE = (
    "Listings are threat actors' unverified claims; groups exaggerate and re-post. "
    "A match below high confidence needs a human check. Never state a breach as confirmed "
    "from this data alone."
)
NOT_FOUND = (
    "Not seen on the leak sites DarkCrawl tracks. This is not a statement that the company is safe."
)


def _core_name(text: str) -> str:
    words = [w for w in _normal(text).split() if w not in _LEGAL_FORMS]
    return " ".join(words)


def listing_basis(listing: LeakListing, target: Target, query: str = "") -> str | None:
    """How the listing is tied to the merchant, or None when it is not:
    - `website`: a website fact whose host is the merchant's domain or a subdomain of it
      (compared by registrable host);
    - `domain`: DarkCrawl matched it by domain, with high confidence, for a query that is
      exactly the merchant's domain or registrable domain;
    - `name`: its published name is exactly the merchant's name (legal forms aside). DarkCrawl
      warns a different company with the same name is possible, so this needs review.
    A website fact for another domain proves it is someone else, and a name that merely
    contains the brand (such as "<brand> Logistics") is not the merchant."""
    if listing.anonymous:
        return None
    match = listing.match
    if match is not None and match.confidence not in STRONG_MATCHES:
        return None
    hosts = {host_of(f.value or "") for f in listing.facts.get("website", [])} - {""}
    if any(target.owns(h) for h in hosts):
        return "website"
    if hosts:
        return None
    by_domain = match is not None and match.how == "domain" and match.confidence == "high"
    if by_domain and query in {target.domain, target.registrable}:
        return "domain"  # exact strings only: never a host parsed out of the model's text
    victim_host = host_of(listing.victim)
    if victim_host and target.owns(victim_host):
        return "domain"
    label = target.label if len(target.label) >= MIN_LABEL else ""
    names = {_core_name(n) for n in (label, *target.brands)} - {""}
    return "name" if _core_name(listing.victim) in names else None


def listing_names_merchant(listing: LeakListing, target: Target, query: str = "") -> bool:
    return listing_basis(listing, target, query) is not None


def leak_query(raw: str, target: Target) -> str | None:
    """The leak check takes only the merchant's own names, exactly: its domain, its
    registrable domain, its name or a brand. The string checked is the string sent, and no
    host is ever parsed out of it (so `evil.example@shopwave.example` is refused)."""
    query = " ".join(raw.split()).lower()
    return query if query in {target.domain, target.registrable, *target.terms} else None


def time_left_text(seconds: int) -> str:
    """`2d 15h` from a number of seconds: built here, never copied from the answer."""
    seconds = max(0, min(int(seconds), 10 * 365 * 86400))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    return f"{days}d {hours}h" if days else f"{hours}h {rest // 60}m"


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

"""Coverage: which DarkCrawl calls a run made, which worked, and what that means for the report.

If nothing worked, or the leak-site check never did, the risk level is unknown, never "none".
If some checks failed, the report says how many and which.
"""

from dataclasses import dataclass
from typing import Any

from payments_agent.models import Check


def check_for(name: str, raw: dict[str, Any], *, ok: bool, detail: str) -> Check:
    """How a call is named in the report's coverage line."""
    query = str(raw.get("query", ""))[:60]
    kinds = {
        "check_leak_sites": ("leak", f"leak-site check ({query})"),
        "leak_site_context": ("context", f"leak-site context ({raw.get('kind', '')})"),
        "search_onion_index": ("index", f"onion index search ({query})"),
        "ask_kipp": ("kipp", "Kipp follow-up"),
    }
    if name == "search_stored_pages":
        telegram = raw.get("source") == "telegram"
        kind, label = (
            ("telegram", f"Telegram search ({query})")
            if telegram
            else ("pages", f"stored pages search ({query})")
        )
    else:
        kind, label = kinds.get(name, ("other", name))
    return Check(kind=kind, label=label, ok=ok, detail="" if ok else detail)


CHECKED_KINDS = (
    ("leak", "leak sites"),
    ("pages", "stored pages"),
    ("telegram", "Telegram"),
    ("index", "onion index"),
)


@dataclass(frozen=True)
class Coverage:
    total: int
    failed: tuple[str, ...]
    checked: str  # "leak sites, stored pages, Telegram, onion index" (what worked)
    unknown: bool  # nothing worked, or the leak-site check never did


def coverage(checks: list[Check]) -> Coverage:
    worked = {c.kind for c in checks if c.ok}
    failed = tuple(f"{c.label}: {c.detail}" for c in checks if not c.ok)
    checked = ", ".join(label for kind, label in CHECKED_KINDS if kind in worked)
    unknown = not worked or "leak" not in worked
    return Coverage(total=len(checks), failed=failed, checked=checked, unknown=unknown)

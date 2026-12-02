"""The agent's tools: DarkCrawl calls wrapped with strict schemas, input guards and timeouts.

The model chooses which tool to call and with what words, but it cannot widen what a call
does: every query must name the merchant, nothing personal may go into a query, Kipp is asked
at most once, and every result comes back masked, cut and framed as untrusted data.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from payments_agent.config import (
    MAX_RESULTS_PER_CALL,
    Target,
)
from payments_agent.coverage import check_for
from payments_agent.darkcrawl import (
    CaptureHit,
    DarkCrawlAccessError,
    DarkCrawlClient,
    DarkCrawlError,
    LeakListing,
    MessageHit,
)
from payments_agent.kipp import ask_kipp
from payments_agent.leakview import (
    LEAK_GUIDANCE,
    NOT_FOUND,
    group_activity,
    group_name,
    leak_query,
    listing_basis,
    listing_names_merchant,
    listing_signal_text,
    time_left_text,
)
from payments_agent.models import Check, Signal
from payments_agent.privacy import find_violations
from payments_agent.signals import (
    UNTRUSTED_NOTE,
    SignalStore,
    capture_ref,
    frame,
    onion_host,
    safe_id,
    telegram_ref,
)


def _schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_QUERY = {
    "type": "string",
    "description": "Words to search for. Must contain the merchant's "
    "domain or one of its brand names. At most 120 characters.",
}

TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "check_leak_sites",
        "description": (
            "Ask DarkCrawl's leak library whether a ransomware group lists the merchant on its "
            "leak site. Call this first, with the merchant's domain, and again with a brand "
            "name if the brand differs from the domain. Listings are a group's claim, never a "
            "confirmed breach."
        ),
        "strict": True,
        "input_schema": _schema(
            {
                "query": {
                    "type": "string",
                    "description": "The merchant's domain or a brand name.",
                },
                "min_confidence": {"type": "string", "enum": ["high", "medium"]},
            }
        ),
    },
    {
        "name": "leak_site_context",
        "description": (
            "Context about ransomware groups: 'recent' gives how many listings each group "
            "posted in the last 7 days; 'countdowns' gives deadlines due within 7 days and "
            "whether the merchant's listing has one. Call it when check_leak_sites found a "
            "listing."
        ),
        "strict": True,
        "input_schema": _schema({"kind": {"type": "string", "enum": ["recent", "countdowns"]}}),
    },
    {
        "name": "search_stored_pages",
        "description": (
            "Full-text search of the onion pages (source 'pages') or public Telegram messages "
            "(source 'telegram') DarkCrawl has stored. Use it to find card shops, combo lists, "
            "customer-data sales, phishing kits and talk that mention the merchant's domain "
            "or brand."
        ),
        "strict": True,
        "input_schema": _schema(
            {
                "query": _QUERY,
                "source": {"type": "string", "enum": ["pages", "telegram"]},
            }
        ),
    },
    {
        "name": "search_onion_index",
        "description": (
            "DarkCrawl's onion search (stored pages first, then its onion index). Use it for "
            "fake checkout or login pages and phishing kits that copy the merchant's brand."
        ),
        "strict": True,
        "input_schema": _schema({"query": _QUERY}),
    },
    {
        "name": "ask_kipp",
        "description": (
            "Ask Kipp, DarkCrawl's read-only research agent, ONE focused follow-up question "
            "when a finding needs a detail the searches did not give (for example when an offer "
            "was first posted, or how much data it claims). Allowed once per run; it can take a "
            "minute or two."
        ),
        "strict": True,
        "input_schema": _schema(
            {
                "question": {
                    "type": "string",
                    "description": "One question that names the merchant's domain or brand. "
                    "At most 400 characters.",
                },
            }
        ),
    },
]


class _LeakIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=120)
    min_confidence: Literal["high", "medium"]


class _ContextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["recent", "countdowns"]


class _SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=120)
    source: Literal["pages", "telegram"] = "pages"


class _KippIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=10, max_length=400)


@dataclass(frozen=True)
class ToolOutcome:
    text: str
    is_error: bool = False


_BASIS_RANK = {"website": 3, "domain": 2, "name": 1}


class ToolInputError(ValueError):
    pass


@dataclass
class ToolExecutor:
    client: DarkCrawlClient
    target: Target
    deadline: float
    store: SignalStore = field(default_factory=SignalStore)
    context: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    kipp_used: bool = False
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic

    def run(self, name: str, raw: dict[str, Any]) -> ToolOutcome:
        handlers: dict[str, Callable[[dict[str, Any]], ToolOutcome]] = {
            "check_leak_sites": self._check_leaks,
            "leak_site_context": self._leak_context,
            "search_stored_pages": self._search_pages,
            "search_onion_index": self._search_index,
            "ask_kipp": self._ask_kipp,
        }
        handler = handlers.get(name)
        self.client.deadline, self.client.monotonic = self.deadline, self.monotonic
        self.client.sleep = self.sleep
        if self.monotonic() >= self.deadline:
            return ToolOutcome("Time limit reached; no more calls in this run.", True)
        if handler is None:
            return ToolOutcome(f"Unknown tool {name!r}. Use only the tools listed.", True)
        try:
            outcome = handler(raw)
        except (ValidationError, ToolInputError) as exc:
            detail = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            return ToolOutcome(f"Input refused: {detail}", True)  # no call was made
        except DarkCrawlAccessError:
            raise  # a refused key or account: the run stops, nothing is reported
        except DarkCrawlError as exc:
            self.checks.append(check_for(name, raw, ok=False, detail=exc.code))
            return ToolOutcome(f"DarkCrawl call failed: {exc}", True)
        self.checks.append(check_for(name, raw, ok=not outcome.is_error, detail="FAILED"))
        return outcome

    def _guard(self, words: str) -> str:
        text = " ".join(words.split())
        if not self.target.mentions(text):
            raise ToolInputError(
                f"the text must name the merchant: one of {list(self.target.terms)}"
            )
        if find_violations(text):
            raise ToolInputError("the text must not contain personal data or secrets")
        return text

    def _report(self, header: str, found: list[Signal], repeats: list[Signal]) -> ToolOutcome:
        lines = [header]
        if repeats:
            lines.append("Already seen: " + ", ".join(s.id for s in repeats) + ".")
        if self.store.dropped:
            lines.append(f"Signal limit reached; {self.store.dropped} result(s) not kept.")
        if found:
            lines.extend([UNTRUSTED_NOTE, *(frame(s) for s in found)])
        return ToolOutcome("\n".join(lines))

    def _keep(self, added: list[tuple[Signal | None, bool]]) -> tuple[list[Signal], list[Signal]]:
        new = [s for s, fresh in added if s is not None and fresh]
        old = [s for s, fresh in added if s is not None and not fresh]
        return new, old

    def _add_listing(self, listing: LeakListing, query: str = "") -> tuple[Signal | None, bool]:
        """A listing seen twice keeps one signal, upgraded to the stronger tie to the merchant
        (website > domain > name), whatever order the calls came in."""
        posted = listing.posted_at.value if listing.posted_at else None
        hosts = [onion_host(s.host or s.listing_url or "") for s in listing.leak_sites]
        host = next((h for h in hosts if h), "")
        key = f"leak:{listing.group}:{posted or listing.first_seen_by_dark_crawl}"
        tie = {
            "match": listing.match.confidence if listing.match else "medium",
            "basis": listing_basis(listing, self.target, query) or "",
        }
        known = self.store.get(key)
        if known is not None:
            if _BASIS_RANK.get(tie["basis"], 0) > _BASIS_RANK.get(known.facts.get("basis", ""), 0):
                return self.store.update_facts(key, tie), False
            return known, False
        return self.store.add(
            key=key,
            kind="leak_listing",
            title=f"Leak-site listing by group {listing.group[:48]}",
            text=listing_signal_text(listing),
            source_ref=f"leak site {host}" if host else "DarkCrawl leak library (no leak site)",
            date=posted or listing.first_seen_by_dark_crawl or "",
            date_kind="posted" if posted else "fetched",
            facts={"group": listing.group[:48], "status": listing.status, **tie},
        )

    def _check_leaks(self, raw: dict[str, Any]) -> ToolOutcome:
        args = _LeakIn.model_validate(raw)
        query = leak_query(args.query, self.target)
        if query is None:
            raise ToolInputError("the leak check takes only the merchant's domain or a brand")
        answer = self.client.leaks_check(query, min_confidence=args.min_confidence)
        mine = [x for x in answer.listings if listing_names_merchant(x, self.target, query)]
        new, old = self._keep([self._add_listing(x, query) for x in mine])
        if not mine:
            return ToolOutcome(f"check_leak_sites: no listing of this merchant found. {NOT_FOUND}")
        header = f"check_leak_sites: {len(mine)} listing(s) of this merchant. {LEAK_GUIDANCE}"
        return self._report(header, new, old)

    def _context_block(self, header: str, lines: list[str]) -> str:
        self.context = [*self.context, *(x for x in lines if x not in self.context)]
        body = "\n".join(lines) or "nothing listed"
        block = f'<untrusted_data kind="leak_context">\n{body}\n</untrusted_data>'
        return f"{header}\n{UNTRUSTED_NOTE}\n{block}"

    def _leak_context(self, raw: dict[str, Any]) -> ToolOutcome:
        args = _ContextIn.model_validate(raw)
        if args.kind == "recent":
            answer = self.client.leaks_recent(days=7)
            header = "leak_site_context recent (counts per group only, no victim names):"
            return ToolOutcome(self._context_block(header, group_activity(answer.listings)))
        answer = self.client.leaks_countdowns(within_hours=168)
        mine = [x for x in answer.listings if listing_names_merchant(x, self.target)]
        lines = [
            f"{len(answer.listings)} listing(s) across tracked groups reach a stated "
            "deadline within 7 days."
        ]
        lines += [
            f"The merchant's listing by {group_name(x)} states a deadline with "
            f"{time_left_text(x.time_left.seconds)} left when the board was last read."
            for x in mine
            if x.time_left
        ]
        text = self._context_block("leak_site_context countdowns:", lines)
        new, old = self._keep([self._add_listing(x) for x in mine])
        report = self._report("", new, old).text.strip()
        return ToolOutcome(f"{text}\n{report}".strip())

    def _add_hit(self, hit: CaptureHit | MessageHit) -> tuple[Signal | None, bool]:
        if isinstance(hit, MessageHit):
            return self.store.add(
                key=f"tg:{hit.channel_id}:{hit.message_id}",
                kind="telegram",
                title=hit.title or hit.channel,
                text=hit.snippet,
                source_ref=telegram_ref(hit.channel, hit.channel_id, hit.message_id, self.target),
                refs=(f"telegram {hit.channel_id}",),
                date=hit.posted_at,
                date_kind="posted",
            )
        capture = safe_id(hit.capture_id)
        return self.store.add(
            key=f"cap:{capture or hit.url}",
            kind="page",
            title=hit.title,
            text=hit.snippet,
            source_ref=capture_ref(capture, hit.host or hit.url),
            date=hit.fetched_at,
            refs=(f"capture {capture}" if capture else "", onion_host(hit.host or hit.url)),
        )

    def _search_pages(self, raw: dict[str, Any]) -> ToolOutcome:
        args = _SearchIn.model_validate(raw)
        hits = self.client.search_captures(
            self._guard(args.query), source=args.source, limit=MAX_RESULTS_PER_CALL
        )
        new, old = self._keep([self._add_hit(h) for h in hits[:MAX_RESULTS_PER_CALL]])
        return self._report(
            f"search_stored_pages ({args.source}): {len(hits)} result(s).", new, old
        )

    def _search_index(self, raw: dict[str, Any]) -> ToolOutcome:
        args = _SearchIn.model_validate({**raw, "source": "pages"})
        reply = self.client.search(self._guard(args.query), limit=MAX_RESULTS_PER_CALL)
        added = []
        for result in reply.data.web[:MAX_RESULTS_PER_CALL]:
            capture = safe_id(result.capture_id)
            added.append(
                self.store.add(
                    key=f"cap:{capture or result.url}",
                    kind="page" if capture else "search_result",
                    title=result.title,
                    text=result.description,
                    source_ref=capture_ref(capture, result.url),
                    date=result.fetched_at or "",
                    refs=(f"capture {capture}" if capture else "", onion_host(result.url)),
                )
            )
        new, old = self._keep(added)
        return self._report(f"search_onion_index: {len(reply.data.web)} result(s).", new, old)

    def _ask_kipp(self, raw: dict[str, Any]) -> ToolOutcome:
        args = _KippIn.model_validate(raw)
        if self.kipp_used:
            raise ToolInputError("Kipp has already been asked once in this run")
        question = self._guard(args.question)
        self.kipp_used = True
        header, is_error, added = ask_kipp(
            self.client,
            self.store,
            question,
            deadline=self.deadline,
            sleep=self.sleep,
            monotonic=self.monotonic,
        )
        if added is None:
            return ToolOutcome(header, is_error)
        new, old = self._keep([added])
        return self._report(header, new, old)

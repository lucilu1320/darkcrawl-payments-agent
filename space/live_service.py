"""What the hosted page does, without any Gradio: run the offline demo, check the live inputs
and run one live check under the limits. Kept apart from the UI so it can be tested.

Rules (all enforced here, on the server):
- keys come only from the environment and never reach the page, an error message or a log;
- a live check runs in two steps: a fast `authorize` (passcode, input, caps) that issues a
  one-use ticket, then the slow `run_ticket`, which runs only for a valid, unused ticket;
- nothing is stored: reports are rendered in memory and returned;
- the log holds counts only, never a domain, a brand, an address or an error's text.
"""

import asyncio
import html
import logging
import os
import secrets
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

from live_limits import (
    LIVE_QUEUE_DEPTH,
    MAX_TICKET_SECONDS,
    WRONG_DELAY_S,
    WRONG_PASSCODE,
    Limiter,
    Tickets,
    client_key,
    header_shape,
    passcode_matches,
    passcode_strong,
    ticket_ttl,
)
from publicsuffixlist import PublicSuffixList

from payments_agent.config import ANALYSIS_SECONDS, ConfigError, Settings, Target
from payments_agent.darkcrawl import DarkCrawlAccessError, DarkCrawlClient
from payments_agent.demo import DEMO_BRANDS, DEMO_DOMAIN, demo_client, demo_plan
from payments_agent.llm import ClaudeModel
from payments_agent.pipeline import Plan, run_check
from payments_agent.report import Report, privacy_gate, render_markdown, visible_text
from payments_agent.report_html import render_html

log = logging.getLogger("payments_agent.space")

SECRET_NAMES = ("DARKCRAWL_API_KEY", "ANTHROPIC_API_KEY", "DEMO_PASSCODE")
NOT_CONFIGURED = "Live checks are not configured on this page."
KEY_REFUSED = "The DarkCrawl key was refused."
FAILED = "The check could not finish. Try again later."
DONE = "Done."
QUEUED = "Passcode accepted. The live check is queued; it can take a few minutes."
EXPIRED = "This check has expired or was already used. Run it again."
QUEUE_FULL = "The live queue is full. Try again in a few minutes."
ALREADY_WAITING = "You already have a check waiting."
FRAME_HEIGHT_PX = 900

_PSL = PublicSuffixList()  # the pinned, bundled snapshot; no network

Stage = Callable[[str], None]
Sleep = Callable[[float], Awaitable[None]]


class LiveError(Exception):
    """An input problem whose message is safe to show as it is."""

    def __init__(self, message: str, *, public: bool = True) -> None:
        super().__init__(message)
        self.public = public


def live_configured(env: Mapping[str, str]) -> bool:
    """True only when both keys are set and the passcode is strong: at least 16 characters, 10
    of them different (values are never read out)."""
    keys = all(env.get(name, "").strip() for name in SECRET_NAMES)
    return keys and passcode_strong(env.get("DEMO_PASSCODE", "").strip())


def ticket_life() -> float:
    """How long an approved check may wait, from the run's own time limits; the 45-minute cap
    when those settings cannot be read."""
    try:
        run_seconds = Settings.from_env().max_seconds + ANALYSIS_SECONDS
    except ConfigError:
        return MAX_TICKET_SECONDS
    return ticket_ttl(run_seconds)


def redact_secrets(text: str, env: Mapping[str, str] | None = None) -> str:
    """Belt and braces: blank out any configured secret value that reached the text."""
    source = os.environ if env is None else env
    for name in SECRET_NAMES:
        value = source.get(name, "").strip()
        if len(value) >= 4:
            text = text.replace(value, "[redacted]")
    return text


def validate(domain: str, brand: str) -> Target:
    """Parse the operator's inputs. Refuses IP addresses, hosting-platform suffixes and anything
    that is not a domain (Target.parse), and, for live checks only, onion addresses and names
    under a suffix the Public Suffix List does not know (.local, .test, .example)."""
    brands = [part.strip() for part in brand.split(",") if part.strip()]
    try:
        target = Target.parse(domain, brands)
    except ConfigError as exc:
        raise LiveError(f"Check the domain and brand: {exc}") from exc
    if target.domain.endswith(".onion"):
        raise LiveError(
            "Check the domain: give the merchant's public website, not an onion address."
        )
    if _PSL.publicsuffix(target.domain, accept_unknown=False) is None:
        raise LiveError("Check the domain: it does not end in a known public suffix such as .com.")
    return target


def frame(page: str) -> str:
    """The report page inside a sandboxed frame: no scripts, no forms, no navigation, and its
    own CSS kept apart from the host page."""
    return (
        f'<iframe title="Report" sandbox="" srcdoc="{html.escape(page, quote=True)}" '
        f'style="width:100%;height:{FRAME_HEIGHT_PX}px;border:1px solid #d0d7de;'
        'border-radius:8px;background:#fff"></iframe>'
    )


def _render(report: Report) -> tuple[str, str]:
    """(gated HTML page, gated Markdown): the same privacy gate the CLI applies before writing."""
    page = render_html(report)
    page = privacy_gate(page, check=visible_text(page))
    return page, privacy_gate(render_markdown(report))


def run_demo() -> tuple[str, str]:
    """The offline demo on synthetic data: (framed report page, report.md text)."""
    target = Target.parse(DEMO_DOMAIN, list(DEMO_BRANDS))
    with demo_client() as client:
        report = run_check(target, Settings(), client, demo_plan(), sleep=lambda _: None)
    page, markdown = _render(report)
    return frame(page), markdown


def run_live(target: Target, stage: Stage) -> str:
    """One live check against DarkCrawl and Claude: the framed report page."""
    settings = Settings.from_env()
    model = ClaudeModel(settings.model, fallback=settings.fallback, thinking=settings.thinking)
    plan = Plan(
        mode="live",
        researcher=model,
        research_label=f"Claude ({settings.model}) choosing DarkCrawl tool calls",
        analyst=model,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    with DarkCrawlClient(settings.base_url, settings.darkcrawl_key or "") as client:
        report = run_check(target, settings, client, plan, stage=stage)
    page, _ = _render(report)
    return frame(page)


class Identifier:
    """Turns a request's headers and peer address into a visitor key (or None). Logs the shape
    of the forwarding header once, as a count only, so it can be confirmed on the host."""

    def __init__(self) -> None:
        self._salt = secrets.token_bytes(16)  # per process: keys cannot be linked across restarts
        self._lock = threading.Lock()
        self._logged = False

    def __call__(self, headers: Mapping[str, str], host: str | None) -> str | None:
        with self._lock:
            first, self._logged = not self._logged, True
        if first:
            log.info("first request: %s", header_shape(headers))
        return client_key(headers, host, self._salt)


async def authorize(
    domain: str,
    brand: str,
    passcode: str,
    client: str | None,
    limiter: Limiter,
    tickets: Tickets[Target],
    *,
    env: Mapping[str, str] | None = None,
    sleep: Sleep = asyncio.sleep,
    session: str | None = None,
) -> tuple[str, str | None]:
    """The fast step: (status line, ticket or None). Order: configuration, passcode, input,
    live queue, caps, so a refused request never spends a run. A ticket that expires unused
    gives its run back. A session holds one waiting check (a repeat click replaces and refunds
    it); a known visitor holds one across sessions. A wrong passcode waits
    WRONG_DELAY_S without holding any shared lock, so it never delays anyone else."""
    source = os.environ if env is None else env
    if not live_configured(source):
        return NOT_CONFIGURED, None
    if not passcode_matches(passcode.strip(), source.get("DEMO_PASSCODE", "").strip()):
        await sleep(WRONG_DELAY_S)
        log.info("live check refused: passcode")
        return WRONG_PASSCODE, None
    try:
        target = validate(domain, brand)
    except LiveError as exc:
        return str(exc), None
    tickets.release(session)  # a repeat click replaces this session's waiting check
    if tickets.held_by(client):
        log.info("live check refused: visitor already waiting")
        return ALREADY_WAITING, None
    if tickets.waiting() >= LIVE_QUEUE_DEPTH:
        log.info("live check refused: queue full")
        return QUEUE_FULL, None
    full, refund = limiter.reserve(client)
    if full:
        log.info("live check refused: cap")
        return full, None
    return QUEUED, tickets.issue(target, refund, session=session, owner=client)


def run_ticket(ticket: str | None, tickets: Tickets[Target], *, stage: Stage) -> tuple[str, str]:
    """The slow step: (status line, framed report or ""). Runs only for a valid, unused ticket;
    the target comes from the ticket, never from the browser."""
    target = tickets.redeem(ticket)
    if target is None:
        return EXPIRED, ""
    started = time.monotonic()
    try:
        page = run_live(target, stage)
    except DarkCrawlAccessError:
        log.warning("live check stopped: DarkCrawl key refused")
        return KEY_REFUSED, ""
    except Exception as exc:
        log.warning("live check failed: %s", type(exc).__name__)
        return FAILED, ""
    log.info("live check done in %.0fs", time.monotonic() - started)
    return DONE, redact_secrets(page)

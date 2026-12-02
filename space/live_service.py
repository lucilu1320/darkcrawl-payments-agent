"""What the hosted page does, without any Gradio: run the offline demo, check the live inputs
and run one live check under the limits. Kept apart from the UI so it can be tested.

Rules (all enforced here, on the server):
- keys come only from the environment and never reach the page, an error message or a log;
- a live check needs the passcode, a valid domain and a free slot under the daily caps;
- nothing is stored: reports are rendered in memory and returned;
- the log holds counts only, never a domain, a brand, an address or an error's text.
"""

import html
import logging
import os
import secrets
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from live_limits import Limiter, client_id
from publicsuffixlist import PublicSuffixList

from payments_agent.config import ConfigError, Settings, Target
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
FRAME_HEIGHT_PX = 900

_PSL = PublicSuffixList()  # the pinned, bundled snapshot; no network
_SALT = secrets.token_bytes(16)  # per process: client hashes cannot be linked across restarts

Stage = Callable[[str], None]


class LiveError(Exception):
    """An input problem whose message is safe to show as it is."""

    def __init__(self, message: str, *, public: bool = True) -> None:
        super().__init__(message)
        self.public = public


def live_configured(env: Mapping[str, str]) -> bool:
    """True only when every secret a live check needs is set (values are never read out)."""
    return all(env.get(name, "").strip() for name in SECRET_NAMES)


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


def handle_live(
    domain: str,
    brand: str,
    passcode: str,
    host: str | None,
    limiter: Limiter,
    *,
    stage: Stage,
) -> tuple[str, str]:
    """(status line, framed report or ""). Order: keys, passcode, input, caps, then the run, so
    a wrong passcode or a bad domain never spends a run or reaches DarkCrawl."""
    if not live_configured(os.environ):
        return NOT_CONFIGURED, ""
    client = client_id(host, _SALT)
    refused = limiter.check_passcode(client, passcode)
    if refused:
        log.info("live check refused: passcode")
        return refused, ""
    try:
        target = validate(domain, brand)
    except LiveError as exc:
        return str(exc), ""
    full = limiter.take_run(client)
    if full:
        log.info("live check refused: cap")
        return full, ""
    started = time.monotonic()
    try:
        page = run_live(target, stage)
    except DarkCrawlAccessError:
        log.warning("live check stopped: DarkCrawl key refused")
        return KEY_REFUSED, ""
    except Exception as exc:
        log.warning("live check failed: %s", type(exc).__name__)
        return FAILED, ""
    log.info(
        "live check done in %.0fs; live checks today: %d",
        time.monotonic() - started,
        limiter.runs_today,
    )
    return DONE, redact_secrets(page)

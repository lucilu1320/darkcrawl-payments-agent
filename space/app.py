"""DarkCrawl AI Agent for Payments: the hosted "try it" page (Hugging Face Spaces, Gradio).

Two tabs: an offline demo that needs no keys, and a passcode-gated live check. Every rule
(passcode, caps, input checks, tickets, secrecy) is enforced on the server in live_service and
live_limits; this file only lays out the page and wires the events.

A live check is two events. `authorize_live` is fast and not limited: it checks the passcode,
the input and the caps, and puts a one-use ticket in a State. The State's change starts
`run_ticketed`, the only slow event, one at a time. A refused click never reaches that queue,
and a request to join it without a live ticket is turned away by `ticket_ready` first.
"""

import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Literal

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))  # the vendored payments_agent copy and the helper modules

import gradio as gr  # noqa: E402
import live_service  # noqa: E402
import share_meta  # noqa: E402
from live_limits import PER_CLIENT_DAILY, Limiter, Tickets, daily_cap_from_env  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402

from payments_agent.branding import APP_TITLE, DATA_CREDIT  # noqa: E402
from payments_agent.config import Target  # noqa: E402

SITE_URL = "https://darkcrawl.dev"
QUEUE_SIZE = 50
DEMO_KEEP_SECONDS = 3600
BLACK = "#0a0a0a"
FONT = ("Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif")

LIVE_ENABLED = live_service.live_configured(os.environ)
DAILY_CAP = daily_cap_from_env(os.environ)
LIMITER = Limiter(daily_cap=DAILY_CAP)
TICKETS: Tickets[Target] = Tickets(ttl=live_service.ticket_life())
IDENTIFY = live_service.Identifier()
_DEMO_DIR = Path(tempfile.mkdtemp(prefix="payments-agent-demo-"))  # synthetic reports only


def source_url(raw: str) -> str | None:
    """SOURCE_URL when it is an https link; otherwise no link is shown."""
    value = raw.strip()
    return value if value.startswith("https://") and " " not in value else None


# The DarkCrawl mark: an ink disc with a crescent-shaped hole (official geometry, 64-unit grid,
# fill-rule evenodd, so the light is a true hole and the ink follows the text colour).
MARK_PATH = (
    "M4 32a28 28 0 1 0 56 0a28 28 0 1 0 -56 0Z"
    "M22.53 11.04A23 23 0 1 0 49.47 46.96A23 23 0 0 1 22.53 11.04Z"
)
LOGO_HTML = (
    f'<a href="{SITE_URL}" aria-label="DarkCrawl" style="display:inline-flex;align-items:center;'
    'gap:10px;padding:0;color:inherit;text-decoration:none">'
    '<svg viewBox="0 0 64 64" width="30" height="30" aria-hidden="true">'
    f'<path fill="currentColor" fill-rule="evenodd" d="{MARK_PATH}"></path></svg>'
    '<span class="dc-wordmark">darkcrawl</span></a>'
)

# The wordmark as on darkcrawl.dev: Newsreader 600, self-hosted (the one font file the server
# may hand out), 27 px, 23 px on phones. The logo block's own padding is removed so the logo
# lines up with the title.
WORDMARK_FONT = HERE / "newsreader-600-wordmark.woff2"
PAGE_CSS = (
    ".dc-logo .html-container { padding: 0 !important; }\n"
    "@font-face { font-family: 'Newsreader'; "
    f"src: url('/gradio_api/file={WORDMARK_FONT}') format('woff2'); "
    "font-weight: 600; font-style: normal; font-display: swap; }\n"
    "@font-face { font-family: 'Newsreader Fallback'; "
    "src: local('Times New Roman'), local('Liberation Serif'); size-adjust: 110.4%; "
    "ascent-override: 66.6%; descent-override: 24%; line-gap-override: 0%; }\n"
    ".dc-wordmark { font-family: 'Newsreader', 'Newsreader Fallback', serif; "
    "font-weight: 600; letter-spacing: -0.02em; font-size: 27px; line-height: 1; }\n"
    "@media (max-width: 760px) { .dc-wordmark { font-size: 23px; } }"
)

SOURCE = source_url(os.environ.get("SOURCE_URL", ""))
LINKS = (f"[Source code]({SOURCE}) · " if SOURCE else "") + f"[DarkCrawl]({SITE_URL})"
INTRO_LEAD = "Give it a merchant's domain."
TAB_TITLE = "AI Agent for Payments · DarkCrawl"
SHARE_IMAGE = "https://darkcrawl.dev/og/default.png"

INTRO = (
    f"# {APP_TITLE}\n\n"
    f"{INTRO_LEAD} The agent searches DarkCrawl's dark-web data (leak sites, "
    "stored onion pages, Telegram channels) with Claude choosing the follow-up searches, and can "
    "ask Kipp, DarkCrawl's agent, one focused follow-up question. It then turns what it finds "
    "into a short, prioritised list of payment-risk actions, each citing the "
    "evidence behind it. It is read-only: it never downloads leaked files, never buys anything "
    f"and never shows personal data.\n\n{LINKS}"
)
DEMO_GUIDE = (
    "The demo checks a made-up merchant, **shopwave.example**, on synthetic data with recorded "
    "model answers, so it needs no keys and makes no live calls. Read the actions first: they "
    "are ordered by what to do now. Then look at finding **F4**: the stored page tried to steer "
    "the automated analysis, so the agent kept it at medium, marked it for human review and "
    "tagged its actions **verify first**."
)
LIVE_NOTICE = (
    "For the Razorpay AI Builders review. Results come from DarkCrawl's dark-web data; "
    "a listing is a claim, not proof; not found is not safe."
)

THEME = gr.themes.Base(
    primary_hue="neutral", secondary_hue="neutral", neutral_hue="neutral", font=FONT
).set(
    button_primary_background_fill=BLACK,
    button_primary_background_fill_hover="#262626",
    button_primary_text_color="#ffffff",
    button_primary_border_color=BLACK,
    button_primary_background_fill_dark="#ffffff",
    button_primary_background_fill_hover_dark="#e5e5e5",
    button_primary_text_color_dark=BLACK,
    button_primary_border_color_dark="#ffffff",
)


def live_notice() -> str:
    """The text above the live form: the review notice, or why the form is switched off."""
    if not LIVE_ENABLED:
        return f"**Live checks are not configured.** {LIVE_NOTICE}"
    return (
        f"{LIVE_NOTICE}\n\nNeeds the review passcode. At most {PER_CLIENT_DAILY} live checks "
        f"per visitor and {DAILY_CAP} in all per day; one runs at a time and each can take a few "
        "minutes. Nothing is stored: the report exists only on this page."
    )


def _prune_demo_dirs() -> None:
    cutoff = time.time() - DEMO_KEEP_SECONDS
    for old in _DEMO_DIR.iterdir():
        if old.is_dir() and old.stat().st_mtime < cutoff:
            shutil.rmtree(old, ignore_errors=True)


def run_demo() -> tuple[str, str]:
    """The demo report in a sandboxed frame, and its own report.md for download."""
    page, markdown = live_service.run_demo()
    _prune_demo_dirs()
    md_path = Path(tempfile.mkdtemp(dir=_DEMO_DIR)) / "report.md"
    md_path.write_text(markdown, encoding="utf-8")
    return page, str(md_path)


async def authorize_live(
    domain: str, brand: str, passcode: str, request: gr.Request
) -> tuple[str, Any]:
    """The fast step: a status line, and a ticket for the State only when the check may run."""
    headers = dict(request.headers) if request is not None else {}
    host = request.client.host if request is not None and request.client is not None else None
    session = request.session_hash if request is not None else None
    status, ticket = await live_service.authorize(
        domain or "",
        brand or "",
        passcode or "",
        IDENTIFY(headers, host),
        LIMITER,
        TICKETS,
        session=session,
    )
    return status, ticket if ticket else gr.skip()


_PROGRESS = gr.Progress()  # Gradio fills a Progress default with the caller's progress bar


def ticket_ready(ticket: str | None) -> dict[str, Any]:
    """Runs when the slow event asks to join the queue: only a session holding an unexpired,
    unused ticket gets a place. It only looks; run_ticketed redeems."""
    ready = TICKETS.peek(ticket)
    verdict: dict[str, Any] = gr.validate(ready, "" if ready else live_service.EXPIRED)
    return verdict


def run_ticketed(ticket: str | None, progress: gr.Progress = _PROGRESS) -> tuple[str, str]:
    """The slow step, started by a new ticket in the State."""

    def stage(text: str) -> None:
        progress(None, desc=text)

    return live_service.run_ticket(ticket, TICKETS, stage=stage)


def _demo_tab() -> None:
    with gr.Tab("Demo (no keys)"):
        gr.Markdown(DEMO_GUIDE)
        button = gr.Button("Run the demo", variant="primary")
        report = gr.HTML(label="Report")
        download = gr.File(label="report.md", interactive=False)
        button.click(
            run_demo,
            outputs=[report, download],
            concurrency_limit=2,
            concurrency_id="demo",
            api_visibility="private",
        )


def _textbox(
    label: str, placeholder: str, kind: Literal["text", "password"] = "text"
) -> gr.Textbox:
    box: gr.Textbox = gr.Textbox(
        label=label, placeholder=placeholder, type=kind, interactive=LIVE_ENABLED, max_lines=1
    )
    return box


def _live_tab() -> None:
    with gr.Tab("Live check"):
        gr.Markdown(live_notice())
        with gr.Row():
            domain = _textbox("Merchant domain", "Enter the merchant's domain")
            brand = _textbox("Brand names (optional, comma-separated)", "Enter the brand names")
            passcode = _textbox("Passcode", "Enter the passcode", "password")
        button = gr.Button("Run the live check", variant="primary", interactive=LIVE_ENABLED)
        status = gr.Markdown()
        report = gr.HTML(label="Report")
        ticket = gr.State(None)
        button.click(
            authorize_live,
            inputs=[domain, brand, passcode],
            outputs=[status, ticket],
            concurrency_limit=None,
            api_visibility="private",
        )
        ticket.change(
            run_ticketed,
            validator=ticket_ready,
            inputs=[ticket],
            outputs=[status, report],
            concurrency_limit=1,
            concurrency_id="live",
            api_visibility="private",
        )


def build() -> gr.Blocks:
    with gr.Blocks(title=TAB_TITLE, analytics_enabled=False, delete_cache=(3600, 3600)) as page:
        gr.HTML(LOGO_HTML, js_on_load=None, padding=False, elem_classes=["dc-logo"])
        gr.Markdown(INTRO)
        _demo_tab()
        _live_tab()
        gr.Markdown(f"{DATA_CREDIT}.")
    page.queue(max_size=QUEUE_SIZE, default_concurrency_limit=1, api_open=False)
    blocks: gr.Blocks = page
    return blocks


def configure_logging() -> None:
    """Only this page's own log speaks at INFO, and it holds counts only. Everything else
    (HTTP clients that would log request URLs carrying the domain, the server, Gradio) is
    held at WARNING through the root logger."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("payments_agent.space").setLevel(logging.INFO)


FAVICON = HERE / "favicon-32.png"
TOUCH_ICON = HERE / "apple-touch-icon.png"


def launch_options() -> dict[str, Any]:
    """DarkCrawl's icons, wordmark font and share tags in place of Gradio's, and no Gradio
    footer (our own line stays). The touch icon and the font are the only extra files the
    server may hand out. SSR and the PWA manifest stay off so the page is the one tested."""
    tags = share_meta.share_tags(title=APP_TITLE, description=INTRO_LEAD, image=SHARE_IMAGE)
    return {
        "theme": THEME,
        "css": PAGE_CSS,
        "favicon_path": str(FAVICON),
        "footer_links": [],
        "allowed_paths": [str(TOUCH_ICON), str(WORDMARK_FONT)],
        "head": f'<link rel="apple-touch-icon" href="/gradio_api/file={TOUCH_ICON}">',
        "ssr_mode": False,
        "pwa": False,
        "app_kwargs": {"middleware": [Middleware(share_meta.ShareMetaMiddleware, tags=tags)]},
    }


demo = build()

if __name__ == "__main__":
    configure_logging()
    demo.launch(**launch_options())

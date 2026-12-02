"""DarkCrawl AI Agent for Payments: the hosted "try it" page (Hugging Face Spaces, Gradio).

Two tabs: an offline demo that needs no keys, and a passcode-gated live check. Every rule
(passcode, lockout, caps, input checks, secrecy) is enforced on the server in live_service and
live_limits; this file only lays out the page.
"""

import logging
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))  # the vendored payments_agent copy and the helper modules

import gradio as gr  # noqa: E402
import live_service  # noqa: E402
from live_limits import PER_CLIENT_DAILY, Limiter, daily_cap_from_env  # noqa: E402

from payments_agent.branding import APP_TITLE, DATA_CREDIT  # noqa: E402

REPO_URL = "https://github.com/REPLACE-ME/darkcrawl-payments-agent"  # set before uploading
SITE_URL = "https://darkcrawl.dev"
LIVE_QUEUE = 5

LIVE_ENABLED = live_service.live_configured(os.environ)
DAILY_CAP = daily_cap_from_env(os.environ)
LIMITER = Limiter(passcode=os.environ.get("DEMO_PASSCODE", ""), daily_cap=DAILY_CAP)
_DEMO_DIR = Path(tempfile.mkdtemp(prefix="payments-agent-demo-"))  # synthetic report only

INTRO = (
    f"# {APP_TITLE}\n\n"
    "Give it a merchant's domain. The agent searches DarkCrawl's dark-web data (leak sites, "
    "stored onion pages, Telegram channels) with Claude choosing the follow-up searches, then "
    "turns what it finds into a short, prioritised list of payment-risk actions, each citing the "
    "evidence behind it. It is read-only: it never downloads leaked files, never buys anything "
    "and never shows personal data.\n\n"
    f"[Source code]({REPO_URL}) · [DarkCrawl]({SITE_URL})"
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


def live_notice() -> str:
    """The text above the live form: the review notice, or why the form is switched off."""
    if not LIVE_ENABLED:
        return f"**Live checks are not configured.** {LIVE_NOTICE}"
    return (
        f"{LIVE_NOTICE}\n\nNeeds the review passcode. At most {PER_CLIENT_DAILY} live checks "
        f"per visitor and {DAILY_CAP} in all per day; one runs at a time and each can take a few "
        "minutes. Nothing is stored: the report exists only on this page."
    )


def run_demo() -> tuple[str, str]:
    """The demo report in a sandboxed frame, and report.md for download."""
    page, markdown = live_service.run_demo()
    md_path = _DEMO_DIR / "report.md"
    md_path.write_text(markdown, encoding="utf-8")
    return page, str(md_path)


_PROGRESS = gr.Progress()  # Gradio fills a Progress default with the caller's progress bar


def run_live(
    domain: str, brand: str, passcode: str, request: gr.Request, progress: gr.Progress = _PROGRESS
) -> tuple[str, str]:
    """One live check; every limit is applied inside handle_live."""
    host = request.client.host if request is not None and request.client is not None else None

    def stage(text: str) -> None:
        progress(None, desc=text)

    return live_service.handle_live(
        domain or "", brand or "", passcode or "", host, LIMITER, stage=stage
    )


def _demo_tab() -> None:
    with gr.Tab("Demo (no keys)"):
        gr.Markdown(DEMO_GUIDE)
        button = gr.Button("Run the demo", variant="primary")
        report = gr.HTML(label="Report")
        download = gr.File(label="report.md", interactive=False)
        button.click(
            run_demo, outputs=[report, download], concurrency_limit=2, api_visibility="private"
        )


def _live_tab() -> None:
    with gr.Tab("Live check"):
        gr.Markdown(live_notice())
        with gr.Row():
            domain = gr.Textbox(
                label="Merchant domain",
                placeholder="Enter the merchant's domain",
                interactive=LIVE_ENABLED,
                max_lines=1,
            )
            brand = gr.Textbox(
                label="Brand names (optional, comma-separated)",
                placeholder="Enter the brand names",
                interactive=LIVE_ENABLED,
                max_lines=1,
            )
            passcode = gr.Textbox(
                label="Passcode",
                type="password",
                placeholder="Enter the passcode",
                interactive=LIVE_ENABLED,
                max_lines=1,
            )
        button = gr.Button("Run the live check", variant="primary", interactive=LIVE_ENABLED)
        status = gr.Markdown()
        report = gr.HTML(label="Report")
        button.click(
            run_live,
            inputs=[domain, brand, passcode],
            outputs=[status, report],
            concurrency_limit=1,
            concurrency_id="live",
            api_visibility="private",
        )


def build() -> gr.Blocks:
    with gr.Blocks(title=APP_TITLE, analytics_enabled=False, delete_cache=(3600, 3600)) as page:
        gr.Markdown(INTRO)
        _demo_tab()
        _live_tab()
        gr.Markdown(f"{DATA_CREDIT}.")
    page.queue(max_size=LIVE_QUEUE, default_concurrency_limit=1)
    blocks: gr.Blocks = page
    return blocks


def configure_logging() -> None:
    """Only this page's own log speaks at INFO, and it holds counts only. Everything else
    (HTTP clients that would log request URLs carrying the domain, the server, Gradio) is
    held at WARNING through the root logger."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("payments_agent.space").setLevel(logging.INFO)


demo = build()

if __name__ == "__main__":
    configure_logging()
    demo.launch()

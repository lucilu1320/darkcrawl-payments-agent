"""`merchant-risk check <domain> [--brand ...] [--demo] [--out DIR]`."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv
from rich.console import Console

from merchant_risk.branding import APP_NAME, APP_TITLE
from merchant_risk.config import ConfigError, Settings, Target
from merchant_risk.darkcrawl import DarkCrawlClient
from merchant_risk.demo import DEMO_BRANDS, DEMO_DOMAIN, DEMO_TIME, ScriptedModel, demo_client
from merchant_risk.llm import ClaudeModel
from merchant_risk.pipeline import Plan, run_check
from merchant_risk.report import PrivacyGateError, write_reports
from merchant_risk.report_terminal import print_report

app = typer.Typer(
    name=APP_NAME,
    add_completion=False,
    help=f"{APP_TITLE}: dark-web signals from DarkCrawl turned into payment-risk actions.",
)
err = Console(stderr=True)


@app.callback()
def _root() -> None:
    """Commands of the merchant risk agent."""


def _fail(message: str, code: int = 2) -> typer.Exit:
    err.print(f"[bold red]Error:[/] {message}", markup=True, highlight=False)
    return typer.Exit(code)


def _demo_setup(domain: str, brands: list[str]) -> tuple[Target, Settings, DarkCrawlClient, Plan]:
    if domain.strip().lower() != DEMO_DOMAIN:
        raise _fail(
            f"demo mode uses the synthetic merchant {DEMO_DOMAIN}; run: "
            f"merchant-risk check {DEMO_DOMAIN} --demo"
        )
    target = Target.parse(DEMO_DOMAIN, brands or list(DEMO_BRANDS))
    plan = Plan(
        mode="demo (synthetic data, no live calls)",
        researcher=ScriptedModel(),
        research_label="scripted research plan standing in for Claude (demo)",
        analyst=None,
        generated_at=DEMO_TIME,
    )
    return target, Settings(), demo_client(), plan


def _live_setup(domain: str, brands: list[str]) -> tuple[Target, Settings, DarkCrawlClient, Plan]:
    load_dotenv(override=False)
    settings = Settings.from_env()
    missing = settings.missing_live_keys()
    if missing:
        raise _fail(
            f"live mode needs {', '.join(missing)} (environment or .env); "
            "or try the offline demo with --demo"
        )
    target = Target.parse(domain, brands)
    model = ClaudeModel(settings.model, fallback=settings.fallback, thinking=settings.thinking)
    plan = Plan(
        mode="live",
        researcher=model,
        research_label=f"Claude ({settings.model}) choosing DarkCrawl tool calls",
        analyst=model,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    client = DarkCrawlClient(settings.base_url, settings.darkcrawl_key or "")
    return target, settings, client, plan


@app.command()
def check(
    domain: Annotated[str, typer.Argument(help="The merchant's domain, e.g. shopwave.example")],
    brand: Annotated[
        list[str] | None, typer.Option("--brand", "-b", help="A brand name; repeat for more.")
    ] = None,
    demo: Annotated[
        bool, typer.Option("--demo", help="Offline demo on synthetic data, no keys.")
    ] = False,
    out: Annotated[
        Path, typer.Option("--out", help="Folder for report.md and report.html.")
    ] = Path("reports"),
    quiet: Annotated[bool, typer.Option("--quiet", help="Do not print the report.")] = False,
) -> None:
    """Check one merchant and write a prioritised payment-risk report."""
    try:
        setup = _demo_setup if demo else _live_setup
        target, settings, client, plan = setup(domain, brand or [])
    except ConfigError as exc:
        raise _fail(str(exc)) from exc
    with client:
        report = run_check(target, settings, client, plan)
    try:
        md_path, html_path = write_reports(report, out)
    except PrivacyGateError as exc:
        raise _fail(str(exc), 1) from exc
    if not quiet:
        print_report(report)
    Console().print(f"Wrote {md_path} and {html_path}", highlight=False)


def main() -> None:
    app()

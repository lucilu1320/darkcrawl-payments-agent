"""The hosted page's server-side flow: inputs, the fast authorize step, the one-use ticket, the
slow live run, secrecy, and the Gradio wiring."""

import asyncio
import importlib
import logging
import sys
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1] / "space"))

import live_limits
import live_service
from live_limits import Limiter, Tickets

from payments_agent.config import Target

SECRETS = {
    "DARKCRAWL_API_KEY": "dc_live_SECRETVALUE123",
    "ANTHROPIC_API_KEY": "sk-ant-SECRET999",
    "DEMO_PASSCODE": "pass-SECRET-777-long-enough",
}
DOMAIN = "shopwave-test.in"


def test_live_needs_every_key_and_a_long_passcode() -> None:
    assert not live_service.live_configured({})
    assert not live_service.live_configured({"DARKCRAWL_API_KEY": "a", "ANTHROPIC_API_KEY": "b"})
    short = {"DARKCRAWL_API_KEY": "a", "ANTHROPIC_API_KEY": "b", "DEMO_PASSCODE": "x" * 15}
    assert not live_service.live_configured(short)
    assert not live_service.live_configured({**short, "DEMO_PASSCODE": "x" * 16})
    assert live_service.live_configured({**short, "DEMO_PASSCODE": "abcdefghij123456"})


@pytest.mark.parametrize(
    "domain",
    [
        "",
        "not a domain",
        "192.0.2.10",
        "abcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefab.onion",
        "myshopify.com",
        "pay.in",
        "shop.local",
        "shopwave.example",
        "shop.zz",
    ],
)
def test_bad_domains_are_refused_plainly(domain: str) -> None:
    with pytest.raises(live_service.LiveError) as info:
        live_service.validate(domain, "")
    assert info.value.public


def test_a_public_suffix_is_named_as_one() -> None:
    with pytest.raises(live_service.LiveError) as info:
        live_service.validate("gov.in", "")
    assert "gov.in is a public suffix, not a site; enter the site's own domain" in str(info.value)


def test_a_good_domain_and_brand_pass() -> None:
    target = live_service.validate(" https://www.ShopWave-Test.in/ ", "ShopWave, Wave Pay")
    assert target.domain == DOMAIN and target.brands == ("ShopWave", "Wave Pay")


def test_the_demo_produces_the_report_in_a_sandboxed_frame() -> None:
    frame, markdown = live_service.run_demo()
    assert frame.startswith("<iframe") and 'sandbox=""' in frame and "srcdoc=" in frame
    assert "DarkCrawl AI Agent for Payments" in frame and "HIGH RISK" in frame
    assert "<script" not in frame
    assert markdown.startswith("# DarkCrawl AI Agent for Payments: ShopWave")


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _authorize(
    passcode: str = SECRETS["DEMO_PASSCODE"],
    domain: str = DOMAIN,
    limiter: Limiter | None = None,
    sleep: Sleeps | None = None,
    client: str | None = "c1",
) -> tuple[str, str | None]:
    return asyncio.run(
        live_service.authorize(
            domain,
            "ShopWave",
            passcode,
            client,
            limiter or Limiter(daily_cap=25),
            Tickets(),
            env=SECRETS,
            sleep=sleep or Sleeps(),
        )
    )


def test_a_wrong_passcode_waits_then_is_refused_without_a_ticket() -> None:
    sleeps = Sleeps()
    status, ticket = _authorize(passcode="nope", sleep=sleeps)
    assert status == live_limits.WRONG_PASSCODE and ticket is None
    assert sleeps.calls == [live_limits.WRONG_DELAY_S]


def test_others_wrong_attempts_never_refuse_a_right_passcode() -> None:
    limiter = Limiter(daily_cap=25)
    for _ in range(50):
        assert _authorize(passcode="nope", limiter=limiter, client=None)[1] is None
    status, ticket = _authorize(limiter=limiter, client=None)
    assert status == live_service.QUEUED and ticket


def test_bad_input_and_wrong_passcodes_spend_no_run() -> None:
    limiter = Limiter(daily_cap=25)
    assert _authorize(domain="192.0.2.1", limiter=limiter)[0].startswith("Check the domain")
    _authorize(passcode="nope", limiter=limiter)
    assert limiter.runs_today == 0


def test_the_caps_apply_before_a_ticket_is_issued() -> None:
    limiter = Limiter(daily_cap=25)
    for _ in range(5):
        assert _authorize(limiter=limiter)[1]
    assert _authorize(limiter=limiter) == (live_limits.CLIENT_FULL, None)


def test_authorize_without_configuration_says_so() -> None:
    status, ticket = asyncio.run(
        live_service.authorize(DOMAIN, "", "x", "c1", Limiter(daily_cap=1), Tickets(), env={})
    )
    assert (status, ticket) == (live_service.NOT_CONFIGURED, None)


def _ticket(tickets: Tickets[Target]) -> str:
    return tickets.issue(Target.parse(DOMAIN, ["ShopWave"]))


def _run(monkeypatch: pytest.MonkeyPatch, runner: Any) -> tuple[str, str]:
    for key, value in SECRETS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(live_service, "run_live", runner)
    tickets: Tickets[Target] = Tickets()
    return live_service.run_ticket(_ticket(tickets), tickets, stage=lambda _: None)


def test_the_live_run_never_shows_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def leaky(target: Any, stage: Any) -> str:
        return f"<p>{SECRETS['DARKCRAWL_API_KEY']} {SECRETS['ANTHROPIC_API_KEY']}</p>"

    status, page = _run(monkeypatch, leaky)
    assert status == live_service.DONE and "[redacted]" in page
    for value in SECRETS.values():
        assert value not in status and value not in page


def test_errors_inside_the_live_run_are_generic(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(target: Any, stage: Any) -> str:
        raise RuntimeError(f"boom {SECRETS['ANTHROPIC_API_KEY']} {DOMAIN}")

    with caplog.at_level(logging.INFO, logger="payments_agent.space"):
        status, page = _run(monkeypatch, explode)
    assert status == live_service.FAILED and page == ""
    assert "RuntimeError" in caplog.text
    for leak in (SECRETS["ANTHROPIC_API_KEY"], DOMAIN, "boom"):
        assert leak not in caplog.text


def test_a_refused_darkcrawl_key_says_so_without_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    from payments_agent.darkcrawl import DarkCrawlAccessError

    def refused(target: Any, stage: Any) -> str:
        raise DarkCrawlAccessError("DarkCrawl refused the API key (HTTP 401)", status=401)

    assert _run(monkeypatch, refused)[0] == "The DarkCrawl key was refused."


def test_a_used_or_unknown_ticket_never_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Target] = []

    def counted(target: Target, stage: Any) -> str:
        calls.append(target)
        return "<p>ok</p>"

    monkeypatch.setattr(live_service, "run_live", counted)
    tickets: Tickets[Target] = Tickets()
    ticket = _ticket(tickets)
    assert live_service.run_ticket(ticket, tickets, stage=lambda _: None)[1] == "<p>ok</p>"
    for again in (ticket, "", None, "made-up"):
        status, page = live_service.run_ticket(again, tickets, stage=lambda _: None)
        assert status == live_service.EXPIRED and page == ""
    assert [t.domain for t in calls] == [DOMAIN]


def test_a_slow_live_run_never_holds_up_refusals_or_the_demo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    started = threading.Event()

    def slow(target: Any, stage: Any) -> str:
        started.set()
        release.wait(10)
        return "<p>ok</p>"

    monkeypatch.setattr(live_service, "run_live", slow)
    tickets: Tickets[Target] = Tickets()
    worker = threading.Thread(
        target=live_service.run_ticket,
        args=(_ticket(tickets), tickets),
        kwargs={"stage": lambda _: None},
    )
    worker.start()
    assert started.wait(5)
    began = time.monotonic()
    refused = asyncio.run(
        live_service.authorize(
            DOMAIN, "", "nope", "c2", Limiter(daily_cap=25), tickets, env=SECRETS
        )
    )
    assert refused == (live_limits.WRONG_PASSCODE, None)
    assert time.monotonic() - began < live_limits.WRONG_DELAY_S + 1
    assert live_service.run_demo()[0].startswith("<iframe")
    assert worker.is_alive()
    release.set()
    worker.join(5)


def test_the_header_shape_is_logged_once_without_addresses(
    caplog: pytest.LogCaptureFixture,
) -> None:
    identify = live_service.Identifier()
    with caplog.at_level(logging.INFO, logger="payments_agent.space"):
        first = identify({"x-forwarded-for": "81.2.69.160, 81.2.69.142"}, "10.0.0.1")
        identify({"x-forwarded-for": "81.2.69.143"}, "10.0.0.1")
    assert first is not None
    assert caplog.text.count("x-forwarded-for with") == 1
    assert "2 entries" in caplog.text
    for address in ("81.2.69.160", "81.2.69.142", "81.2.69.143", "10.0.0.1"):
        assert address not in caplog.text


def _app(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> ModuleType:
    pytest.importorskip("gradio")
    for name in (*SECRETS, "SOURCE_URL"):
        monkeypatch.delenv(name, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    import app

    return importlib.reload(app)


def test_the_app_disables_live_checks_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, {})
    assert app.LIVE_ENABLED is False
    assert "Live checks are not configured" in app.live_notice()


def test_the_app_disables_live_checks_with_a_short_passcode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _app(monkeypatch, {**SECRETS, "DEMO_PASSCODE": "short"})
    assert app.LIVE_ENABLED is False


def test_the_app_wires_a_fast_check_and_one_slow_run(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, SECRETS)
    assert app.LIVE_ENABLED is True
    fns = {fn.name: fn for fn in app.demo.fns.values()}
    assert fns["authorize_live"].concurrency_limit is None
    assert fns["authorize_live"].concurrency_id != "live"
    slow = fns["run_ticketed"]
    assert (slow.concurrency_limit, slow.concurrency_id) == (1, "live")
    assert slow.targets[0][1] == "change"
    assert fns["run_demo"].concurrency_id == "demo"
    assert all(fn.api_visibility == "private" for fn in fns.values())
    assert app.demo._queue.max_size == 50 and app.demo.api_open is False


def test_the_source_link_shows_only_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "Source code" not in _app(monkeypatch, {}).INTRO
    assert "Source code" not in _app(monkeypatch, {"SOURCE_URL": "javascript:x"}).INTRO
    app = _app(monkeypatch, {"SOURCE_URL": "https://github.com/someone/repo"})
    assert "[Source code](https://github.com/someone/repo)" in app.INTRO


def test_each_demo_run_gets_its_own_download(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, {})
    _, first = app.run_demo()
    _, second = app.run_demo()
    assert first != second and Path(first).name == Path(second).name == "report.md"
    assert Path(first).read_text() == Path(second).read_text()


def test_the_theme_has_black_primary_buttons_and_no_orange(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    theme = _app(monkeypatch, {}).THEME
    assert theme.button_primary_background_fill == "#0a0a0a"
    assert theme.button_primary_text_color == "#ffffff"
    assert theme.primary_500 == theme.neutral_500


def test_only_the_page_log_speaks_at_info(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, {})
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    app.configure_logging()
    assert logging.getLogger("payments_agent.space").isEnabledFor(logging.INFO)
    for name in ("httpx", "httpx2", "httpcore", "anthropic", "gradio", "uvicorn.error", "x"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name
    assert app.demo.analytics_enabled is False


def test_a_full_live_queue_refuses_before_spending_a_run() -> None:
    limiter = Limiter(daily_cap=25)
    tickets: Tickets[Target] = Tickets()
    for _ in range(live_limits.LIVE_QUEUE_DEPTH):
        _ticket(tickets)
    status, ticket = asyncio.run(
        live_service.authorize(
            DOMAIN, "", SECRETS["DEMO_PASSCODE"], None, limiter, tickets, env=SECRETS
        )
    )
    assert (status, ticket) == (live_service.QUEUE_FULL, None) and limiter.runs_today == 0


def test_an_approved_check_that_expires_gives_the_run_back() -> None:
    clock = [0.0]
    limiter = Limiter(daily_cap=1)
    tickets: Tickets[Target] = Tickets(clock=lambda: clock[0], ttl=60)
    status, ticket = asyncio.run(
        live_service.authorize(
            DOMAIN, "", SECRETS["DEMO_PASSCODE"], "c1", limiter, tickets, env=SECRETS
        )
    )
    assert status == live_service.QUEUED and limiter.runs_today == 1
    clock[0] += 61
    assert live_service.run_ticket(ticket, tickets, stage=lambda _: None)[0] == live_service.EXPIRED
    assert limiter.runs_today == 0


def test_the_ticket_life_follows_the_run_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAYMENTS_AGENT_MAX_SECONDS", "60")
    assert live_service.ticket_life() == live_limits.ticket_ttl(60 + 240.0)
    monkeypatch.setenv("PAYMENTS_AGENT_MAX_SECONDS", "not a number")
    assert live_service.ticket_life() == live_limits.MAX_TICKET_SECONDS


def test_the_queue_validator_admits_only_a_live_ticket(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, SECRETS)
    token = app.TICKETS.issue(Target.parse(DOMAIN, ["ShopWave"]))
    assert app.ticket_ready(None)["is_valid"] is False
    assert app.ticket_ready("made-up")["is_valid"] is False
    assert app.ticket_ready(token)["is_valid"] is True
    assert app.TICKETS.redeem(token) is not None  # the validator only looked
    assert app.ticket_ready(token)["is_valid"] is False
    slow = next(fn for fn in app.demo.fns.values() if fn.name == "run_ticketed")
    assert slow.validator is app.ticket_ready


def test_the_darkcrawl_logo_sits_above_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    import re

    app = _app(monkeypatch, {})
    logo = app.LOGO_HTML
    official = (
        "M4 32a28 28 0 1 0 56 0a28 28 0 1 0 -56 0Z"
        "M22.53 11.04A23 23 0 1 0 49.47 46.96A23 23 0 0 1 22.53 11.04Z"
    )
    assert f'd="{official}"' in logo and 'viewBox="0 0 64 64"' in logo
    assert 'fill-rule="evenodd"' in logo and 'fill="currentColor"' in logo
    assert 'href="https://darkcrawl.dev"' in logo and ">darkcrawl<" in logo
    assert "<script" not in logo.lower() and "on" + "load" not in logo.lower()
    assert re.findall(r"https?://[^\"'\s]+", logo) == ["https://darkcrawl.dev"]
    blocks = [b for b in app.demo.blocks.values() if type(b).__name__ in {"HTML", "Markdown"}]
    first, second = blocks[0], blocks[1]
    assert type(first).__name__ == "HTML" and first.value == logo
    assert second.value.startswith("# DarkCrawl AI Agent for Payments")
    assert app.PAGE_CSS.startswith(".dc-logo ") and "dc-logo" in first.elem_classes

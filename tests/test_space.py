"""The hosted page's server-side rules: passcode, lockout, caps, validation, no leaked keys."""

import logging
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1] / "space"))

import live_limits
import live_service
from live_limits import Limiter


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def _limiter(cap: int = 25) -> tuple[Limiter, Clock]:
    clock = Clock()
    return Limiter(passcode="correct horse", daily_cap=cap, clock=clock), clock


def test_the_passcode_is_compared_and_five_wrong_lock_the_client_for_an_hour() -> None:
    limiter, clock = _limiter()
    assert limiter.check_passcode("c1", "correct horse") is None
    for _ in range(4):
        assert limiter.check_passcode("c1", "nope") == live_limits.WRONG_PASSCODE
    assert limiter.check_passcode("c1", "nope") == live_limits.WRONG_PASSCODE
    assert limiter.check_passcode("c1", "correct horse") == live_limits.LOCKED
    assert limiter.check_passcode("c2", "correct horse") is None
    clock.now += 3601
    assert limiter.check_passcode("c1", "correct horse") is None


def test_an_empty_configured_passcode_never_matches() -> None:
    limiter = Limiter(passcode="", daily_cap=25)
    assert limiter.check_passcode("c1", "") == live_limits.WRONG_PASSCODE


def test_daily_and_per_client_caps() -> None:
    limiter, clock = _limiter(cap=7)
    for _ in range(5):
        assert limiter.take_run("c1") is None
    assert limiter.take_run("c1") == live_limits.CLIENT_FULL
    assert limiter.take_run("c2") is None and limiter.take_run("c3") is None
    assert limiter.take_run("c4") == live_limits.DAILY_FULL
    clock.now += 86_400
    assert limiter.take_run("c1") is None


@pytest.mark.parametrize(
    ("raw", "cap"),
    [(None, 25), ("10", 10), ("0", 25), ("500", 25), ("x", 25), ("200", 200), ("1", 1)],
)
def test_the_daily_cap_setting_is_bounded(raw: str | None, cap: int) -> None:
    env = {} if raw is None else {"LIVE_DAILY_CAP": raw}
    assert live_limits.daily_cap_from_env(env) == cap


def test_client_ids_are_hashed_and_salted() -> None:
    a = live_limits.client_id("203.0.113.7", b"salt-1")
    assert "203.0.113.7" not in a and len(a) == 16
    assert a != live_limits.client_id("203.0.113.7", b"salt-2")
    assert live_limits.client_id(None, b"salt-1") == live_limits.client_id("", b"salt-1")


def test_live_needs_every_key() -> None:
    assert not live_service.live_configured({})
    assert not live_service.live_configured({"DARKCRAWL_API_KEY": "a", "ANTHROPIC_API_KEY": "b"})
    full = {"DARKCRAWL_API_KEY": "a", "ANTHROPIC_API_KEY": "b", "DEMO_PASSCODE": "c"}
    assert live_service.live_configured(full)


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


def test_a_good_domain_and_brand_pass() -> None:
    target = live_service.validate(" https://www.ShopWave-Test.in/ ", "ShopWave, Wave Pay")
    assert target.domain == "shopwave-test.in" and target.brands == ("ShopWave", "Wave Pay")


def test_the_demo_produces_the_report_in_a_sandboxed_frame() -> None:
    frame, markdown = live_service.run_demo()
    assert frame.startswith("<iframe") and 'sandbox=""' in frame and "srcdoc=" in frame
    assert "DarkCrawl AI Agent for Payments" in frame and "HIGH RISK" in frame
    assert "<script" not in frame
    assert markdown.startswith("# DarkCrawl AI Agent for Payments: ShopWave")


SECRETS = {
    "DARKCRAWL_API_KEY": "dc_live_SECRETVALUE123",
    "ANTHROPIC_API_KEY": "sk-ant-SECRET999",
    "DEMO_PASSCODE": "pass-SECRET-777",
}


def _handle(
    monkeypatch: pytest.MonkeyPatch,
    runner: Any,
    passcode: str = SECRETS["DEMO_PASSCODE"],
    domain: str = "shopwave-test.in",
) -> tuple[str, str]:
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(live_service, "run_live", runner)
    limiter = Limiter(passcode=SECRETS["DEMO_PASSCODE"], daily_cap=25)
    return live_service.handle_live(
        domain, "ShopWave", passcode, "203.0.113.7", limiter, stage=lambda _: None
    )


def test_the_live_path_never_shows_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def leaky(target: Any, stage: Any) -> str:
        return f"<p>{SECRETS['DARKCRAWL_API_KEY']} {SECRETS['ANTHROPIC_API_KEY']}</p>"

    status, page = _handle(monkeypatch, leaky)
    assert status == live_service.DONE and "[redacted]" in page
    for value in SECRETS.values():
        assert value not in status and value not in page


def test_errors_inside_the_live_path_are_generic(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(target: Any, stage: Any) -> str:
        raise RuntimeError(f"boom {SECRETS['ANTHROPIC_API_KEY']} shopwave-test.in")

    with caplog.at_level(logging.INFO, logger="payments_agent.space"):
        status, page = _handle(monkeypatch, explode)
    assert status == live_service.FAILED and page == ""
    assert SECRETS["ANTHROPIC_API_KEY"] not in status
    logged = caplog.text
    assert "RuntimeError" in logged
    for leak in (SECRETS["ANTHROPIC_API_KEY"], "shopwave-test.in", "203.0.113.7", "boom"):
        assert leak not in logged


def test_a_refused_darkcrawl_key_says_so_without_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    from payments_agent.darkcrawl import DarkCrawlAccessError

    def refused(target: Any, stage: Any) -> str:
        raise DarkCrawlAccessError(
            "DarkCrawl refused the API key (HTTP 401): check ...", status=401
        )

    status, _ = _handle(monkeypatch, refused)
    assert status == "The DarkCrawl key was refused."


def test_wrong_passcode_and_bad_input_never_reach_the_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def counted(target: Any, stage: Any) -> str:
        calls.append(1)
        return "<p>ok</p>"

    assert _handle(monkeypatch, counted, passcode="nope")[0] == live_limits.WRONG_PASSCODE
    assert _handle(monkeypatch, counted, domain="192.0.2.1")[0].startswith("Check the domain")
    assert calls == []
    assert _handle(monkeypatch, counted)[1] == "<p>ok</p>" and calls == [1]


def test_the_app_disables_live_checks_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("gradio")
    import importlib

    for name in SECRETS:
        monkeypatch.delenv(name, raising=False)
    import app

    app = importlib.reload(app)
    assert app.LIVE_ENABLED is False
    assert "Live checks are not configured" in app.live_notice()


def test_only_the_page_log_speaks_at_info(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("gradio")
    import app

    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    app.configure_logging()
    assert logging.getLogger("payments_agent.space").isEnabledFor(logging.INFO)
    for name in ("httpx", "httpx2", "httpcore", "anthropic", "gradio", "uvicorn.error", "x"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name
    assert app.demo.analytics_enabled is False

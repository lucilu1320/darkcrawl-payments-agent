"""The hosted page's waiting checks: one per browser session, one per known visitor."""

import asyncio
import sys
from pathlib import Path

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


def _auth(
    limiter: Limiter, tickets: Tickets[Target], session: str | None, client: str | None
) -> tuple[str, str | None]:
    return asyncio.run(
        live_service.authorize(
            DOMAIN,
            "",
            SECRETS["DEMO_PASSCODE"],
            client,
            limiter,
            tickets,
            env=SECRETS,
            session=session,
        )
    )


def test_a_double_click_while_a_check_runs_leaves_one_waiting_ticket() -> None:
    limiter = Limiter(daily_cap=25)
    tickets: Tickets[Target] = Tickets()
    running = _auth(limiter, tickets, "s1", "c1")[1]
    assert tickets.redeem(running) is not None  # this one is now the running check
    first = _auth(limiter, tickets, "s1", "c1")[1]
    second = _auth(limiter, tickets, "s1", "c1")[1]
    assert first and second and first != second
    assert tickets.waiting() == 1 and limiter.runs_today == 2  # the first click was refunded
    assert tickets.redeem(first) is None and tickets.redeem(second) is not None


def test_a_double_click_does_not_strand_a_queue_place() -> None:
    limiter = Limiter(daily_cap=25)
    tickets: Tickets[Target] = Tickets()
    for _ in range(live_limits.LIVE_QUEUE_DEPTH + 3):
        status, _ = _auth(limiter, tickets, "s1", None)
        assert status == live_service.QUEUED
    assert tickets.waiting() == 1 and limiter.runs_today == 1


def test_a_visitor_gets_one_waiting_check_across_sessions() -> None:
    limiter = Limiter(daily_cap=25)
    tickets: Tickets[Target] = Tickets()
    assert _auth(limiter, tickets, "s1", "c1")[0] == live_service.QUEUED
    assert _auth(limiter, tickets, "s2", "c1") == (live_service.ALREADY_WAITING, None)
    assert _auth(limiter, tickets, "s3", None)[0] == live_service.QUEUED  # unknown visitors
    assert limiter.runs_today == 2

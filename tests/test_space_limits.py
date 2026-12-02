"""The hosted page's limits: passcode compare, caps, visitor identity, one-use tickets."""

import sys
import threading
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1] / "space"))

import live_limits
from live_limits import Limiter, Tickets, client_key, passcode_matches

PASSCODE = "a-long-review-passcode-1234"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def test_the_passcode_matches_only_itself() -> None:
    assert passcode_matches(PASSCODE, PASSCODE)
    assert not passcode_matches("nope", PASSCODE)
    assert not passcode_matches(PASSCODE[:-1], PASSCODE)
    assert not passcode_matches("", "")


def test_a_short_configured_passcode_never_matches() -> None:
    long = "abcdefghij" + "x" * (live_limits.MIN_PASSCODE - 10)
    short = long[:-1]
    assert not passcode_matches(short, short)
    assert passcode_matches(long, long)


def test_daily_and_per_client_caps() -> None:
    clock = Clock()
    limiter = Limiter(daily_cap=7, clock=clock)
    for _ in range(5):
        assert limiter.take_run("c1") is None
    assert limiter.take_run("c1") == live_limits.CLIENT_FULL
    assert limiter.take_run("c2") is None and limiter.take_run("c3") is None
    assert limiter.take_run("c4") == live_limits.DAILY_FULL
    clock.now += 86_400
    assert limiter.take_run("c1") is None


def test_an_unknown_visitor_gets_only_the_daily_cap() -> None:
    limiter = Limiter(daily_cap=8)
    for _ in range(8):
        assert limiter.take_run(None) is None  # never one shared per-visitor bucket
    assert limiter.take_run(None) == live_limits.DAILY_FULL
    assert limiter.runs_today == 8


def test_check_and_take_is_atomic_across_threads() -> None:
    limiter = Limiter(daily_cap=50)
    results: list[str | None] = []
    lock = threading.Lock()
    start = threading.Barrier(20)

    def worker(n: int) -> None:
        start.wait()
        for _ in range(10):
            outcome = limiter.take_run(None if n % 2 else f"c{n}")
            with lock:
                results.append(outcome)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(None) == 50 and limiter.runs_today == 50


@pytest.mark.parametrize(
    ("raw", "cap"),
    [(None, 25), ("10", 10), ("0", 25), ("500", 25), ("x", 25), ("200", 200), ("1", 1)],
)
def test_the_daily_cap_setting_is_bounded(raw: str | None, cap: int) -> None:
    env = {} if raw is None else {"LIVE_DAILY_CAP": raw}
    assert live_limits.daily_cap_from_env(env) == cap


SALT = b"salt-1"


def test_the_rightmost_forwarded_address_identifies_the_visitor() -> None:
    real = client_key({"x-forwarded-for": "81.2.69.142"}, "10.0.0.2", SALT)
    forged = client_key({"x-forwarded-for": "81.2.69.160, 81.2.69.142"}, "10.0.0.2", SALT)
    assert real is not None and real == forged  # left entries are the client's to forge
    other = client_key({"x-forwarded-for": "81.2.69.142, 81.2.69.161"}, "10.0.0.2", SALT)
    assert other != real
    assert "81.2.69.142" not in real and len(real) == 16


def test_identity_is_salted() -> None:
    headers = {"x-forwarded-for": "81.2.69.142"}
    assert client_key(headers, None, b"a") != client_key(headers, None, b"b")


def test_ipv6_visitors_are_grouped_by_their_64() -> None:
    a = client_key({"x-forwarded-for": "2a01:4f8:1:2::1"}, None, SALT)
    b = client_key({"x-forwarded-for": "2a01:4f8:1:2:ffff::9"}, None, SALT)
    c = client_key({"x-forwarded-for": "2a01:4f8:1:3::1"}, None, SALT)
    assert a is not None and a == b and a != c


def test_without_a_forwarded_header_a_public_peer_is_the_visitor() -> None:
    assert client_key({}, "81.2.69.142", SALT) == client_key(
        {"x-forwarded-for": "81.2.69.142"}, None, SALT
    )


@pytest.mark.parametrize(
    ("headers", "host"),
    [
        ({}, "10.1.2.3"),  # the proxy itself: per-visitor limits would become page-wide
        ({}, "127.0.0.1"),
        ({}, None),
        ({}, ""),
        ({"x-forwarded-for": "not-an-address"}, "81.2.69.142"),
        ({"x-forwarded-for": "10.0.0.8, 10.0.0.9"}, "81.2.69.142"),
        ({"x-forwarded-for": "81.2.69.142, garbage, 10.0.0.9"}, "10.0.0.1"),
        ({"x-forwarded-for": " , "}, "10.0.0.1"),
    ],
)
def test_no_usable_identity_means_no_per_visitor_bucket(
    headers: dict[str, str], host: str | None
) -> None:
    assert client_key(headers, host, SALT) is None


def test_header_shape_counts_entries_without_addresses() -> None:
    assert live_limits.header_shape({}) == "no x-forwarded-for header"
    shape = live_limits.header_shape({"x-forwarded-for": "81.2.69.160, 81.2.69.142"})
    assert shape == "x-forwarded-for with 2 entries"


def test_tickets_are_single_use_and_expire() -> None:
    clock = Clock()
    tickets: Tickets[str] = Tickets(clock=clock)
    first = tickets.issue("target-a")
    assert len(first) >= 20 and first != tickets.issue("target-b")
    assert tickets.redeem(first) == "target-a"
    assert tickets.redeem(first) is None
    late = tickets.issue("target-c")
    clock.now += tickets.ttl + 1
    assert tickets.redeem(late) is None
    assert tickets.redeem("") is None and tickets.redeem("made-up") is None


def test_trailing_private_hops_are_skipped_but_nothing_left_of_the_visitor_counts() -> None:
    visitor = client_key({"x-forwarded-for": "81.2.69.142"}, None, SALT)
    hops = client_key({"x-forwarded-for": "81.2.69.142, 10.0.0.9, 127.0.0.1"}, None, SALT)
    forged = client_key({"x-forwarded-for": "81.2.69.160, 81.2.69.142, 10.0.0.9"}, None, SALT)
    assert visitor is not None and visitor == hops == forged


@pytest.mark.parametrize(
    ("passcode", "strong"),
    [
        ("abcdefghij" + "aaaaaa", True),  # 16 characters, 10 distinct
        ("abcdefghi" + "aaaaaaa", False),  # 9 distinct
        ("a" * 40, False),
        ("abcdefghijklmno", False),  # 15 characters
    ],
)
def test_a_passcode_needs_length_and_variety(passcode: str, strong: bool) -> None:
    assert live_limits.passcode_strong(passcode) is strong
    assert passcode_matches(passcode, passcode) is strong


def test_the_ticket_life_covers_the_worst_wait_up_to_45_minutes() -> None:
    depth = live_limits.LIVE_QUEUE_DEPTH
    assert live_limits.ticket_ttl(100.0) == 100.0 * (depth + 1)
    assert live_limits.ticket_ttl(540.0) == min(540.0 * (depth + 1), 2700.0)
    assert live_limits.ticket_ttl(2040.0) == 2700.0


def test_a_ticket_issued_while_a_run_holds_the_slot_redeems_after_300_s() -> None:
    clock = Clock()
    tickets: Tickets[str] = Tickets(clock=clock, ttl=live_limits.ticket_ttl(540.0))
    waiting = tickets.issue("target")
    clock.now += 300
    assert tickets.redeem(waiting) == "target"


def _reserved(limiter: Limiter, tickets: Tickets[str], client: str) -> str:
    message, refund = limiter.reserve(client)
    assert message is None
    return tickets.issue("target", refund)


def test_an_expired_unused_ticket_gives_the_run_back() -> None:
    clock, wall = Clock(), Clock()
    limiter = Limiter(daily_cap=1, clock=wall)
    tickets: Tickets[str] = Tickets(clock=clock, ttl=60)
    token = _reserved(limiter, tickets, "c1")
    assert limiter.runs_today == 1 and limiter.take_run("c2") == live_limits.DAILY_FULL
    clock.now += 61
    assert tickets.redeem(token) is None
    assert limiter.runs_today == 0 and limiter.take_run("c1") is None


def test_expired_tickets_are_refunded_when_swept_and_only_once() -> None:
    clock = Clock()
    limiter = Limiter(daily_cap=5)
    tickets: Tickets[str] = Tickets(clock=clock, ttl=60)
    for _ in range(3):
        _reserved(limiter, tickets, "c1")
    clock.now += 61
    assert tickets.waiting() == 0 and limiter.runs_today == 0
    assert tickets.waiting() == 0 and limiter.runs_today == 0
    for _ in range(5):
        assert limiter.take_run("c1") is None  # the visitor's own count came back too


def test_a_redeemed_ticket_keeps_its_run() -> None:
    limiter = Limiter(daily_cap=5)
    tickets: Tickets[str] = Tickets()
    assert tickets.redeem(_reserved(limiter, tickets, "c1")) == "target"
    assert limiter.runs_today == 1


def test_a_refund_from_an_earlier_day_changes_nothing() -> None:
    wall = Clock()
    limiter = Limiter(daily_cap=5, clock=wall)
    _, refund = limiter.reserve("c1")
    wall.now += 86_400
    assert limiter.take_run("c1") is None
    refund()
    assert limiter.runs_today == 1


def test_peek_does_not_use_the_ticket() -> None:
    clock = Clock()
    tickets: Tickets[str] = Tickets(clock=clock, ttl=60)
    token = tickets.issue("target")
    assert tickets.peek(token) and tickets.peek(token)
    assert not tickets.peek(None) and not tickets.peek("made-up")
    assert tickets.redeem(token) == "target" and not tickets.peek(token)
    late = tickets.issue("target")
    clock.now += 61
    assert not tickets.peek(late)


def test_a_session_holds_one_open_ticket_and_a_replaced_one_is_refunded() -> None:
    limiter = Limiter(daily_cap=5)
    tickets: Tickets[str] = Tickets()
    _, refund = limiter.reserve("c1")
    first = tickets.issue("first", refund, session="s1", owner="c1")
    assert tickets.release("s1") and not tickets.release("s1")
    assert limiter.runs_today == 0 and tickets.redeem(first) is None
    _, refund = limiter.reserve("c1")
    second = tickets.issue("second", refund, session="s1", owner="c1")
    _, refund = limiter.reserve("c1")
    third = tickets.issue("third", refund, session="s1", owner="c1")  # replaces, refunds once
    assert tickets.waiting() == 1 and limiter.runs_today == 1
    assert tickets.redeem(second) is None and tickets.redeem(third) == "third"


def test_held_by_finds_a_visitors_waiting_ticket() -> None:
    tickets: Tickets[str] = Tickets()
    tickets.issue("a", session="s1", owner="c1")
    tickets.issue("b", session="s2")
    assert tickets.held_by("c1") and not tickets.held_by("c2") and not tickets.held_by(None)

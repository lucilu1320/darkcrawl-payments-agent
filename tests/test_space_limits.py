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
    short = "x" * (live_limits.MIN_PASSCODE - 1)
    assert not passcode_matches(short, short)
    long = "x" * live_limits.MIN_PASSCODE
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
        ({"x-forwarded-for": "81.2.69.142, 10.0.0.9"}, "81.2.69.142"),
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
    clock.now += live_limits.TICKET_SECONDS + 1
    assert tickets.redeem(late) is None
    assert tickets.redeem("") is None and tickets.redeem("made-up") is None

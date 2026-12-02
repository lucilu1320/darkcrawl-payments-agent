"""Server-side limits for the hosted page: the passcode compare, daily caps, visitor identity and
one-use tickets. Everything is in memory and resets when the Space restarts.

There is deliberately no lockout after wrong passcodes: behind a shared proxy a stranger could
use it to lock everyone out. A wrong passcode costs a short wait instead (in live_service), and
the passcode itself must be long enough that guessing is hopeless.
"""

import hashlib
import hmac
import ipaddress
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

MIN_PASSCODE = 16  # shorter than this and live checks stay switched off
MIN_DISTINCT = 10  # fewer distinct characters than this and live checks stay switched off
WRONG_DELAY_S = 1.5  # the wait before a wrong passcode is answered
LIVE_QUEUE_DEPTH = 4  # approved checks that may wait for the one running check
MAX_TICKET_SECONDS = 45 * 60.0
PER_CLIENT_DAILY = 5
DEFAULT_DAILY_CAP = 25
DAILY_CAP_RANGE = (1, 200)
IPV6_GROUP = 64  # one visitor's IPv6 network

WRONG_PASSCODE = "Wrong passcode."
DAILY_FULL = "Today's live checks are used up. Try again tomorrow."
CLIENT_FULL = "You have used your live checks for today. Try again tomorrow."

FORWARDED = "x-forwarded-for"


def daily_cap_from_env(env: Mapping[str, str]) -> int:
    """LIVE_DAILY_CAP, a whole number from 1 to 200; anything else means the default, 25."""
    raw = env.get("LIVE_DAILY_CAP", "").strip()
    low, high = DAILY_CAP_RANGE
    if raw.isdigit() and low <= int(raw) <= high:
        return int(raw)
    return DEFAULT_DAILY_CAP


def passcode_strong(passcode: str) -> bool:
    """At least MIN_PASSCODE characters, MIN_DISTINCT of them different."""
    return len(passcode) >= MIN_PASSCODE and len(set(passcode)) >= MIN_DISTINCT


def passcode_matches(given: str, configured: str) -> bool:
    """Constant-time compare. A configured passcode that is not strong never matches."""
    if not passcode_strong(configured):
        return False
    expected = hashlib.sha256(configured.encode()).digest()
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), expected)


def ticket_ttl(run_seconds: float) -> float:
    """How long an approved check may wait: the worst case is a full live queue ahead of it
    plus the running check, each taking its whole time limit. Capped at 45 minutes."""
    return min(run_seconds * (LIVE_QUEUE_DEPTH + 1), MAX_TICKET_SECONDS)


def _address(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(raw.strip().strip("[]"))
    except ValueError:
        return None
    if address.is_private or address.is_loopback or address.is_link_local:
        return None  # a proxy or a local run, not a visitor
    return address


def _rightmost_public(
    entries: list[str],
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    for entry in reversed(entries):
        try:
            parsed = ipaddress.ip_address(entry.strip().strip("[]"))
        except ValueError:
            return None
        if not (parsed.is_private or parsed.is_loopback or parsed.is_link_local):
            return parsed
    return None


def _entries(headers: Mapping[str, str]) -> list[str]:
    return [entry for entry in headers.get(FORWARDED, "").split(",") if entry.strip()]


def client_key(headers: Mapping[str, str], host: str | None, salt: bytes) -> str | None:
    """A salted hash identifying one visitor, or None when there is no usable identity.

    The visitor is the rightmost public X-Forwarded-For entry: the hosting edge appends it, and
    only private hops (internal proxies) can follow it, so those are skipped. Anything to its
    left comes from the client and is never used. A malformed entry ends the search. With no
    such header the peer address is used, unless it is private (the proxy itself). IPv6
    addresses are grouped by their /64."""
    entries = _entries(headers)
    address = _rightmost_public(entries) if entries else _address(host or "")
    if address is None:
        return None
    group = (
        str(ipaddress.ip_network(f"{address}/{IPV6_GROUP}", strict=False))
        if address.version == 6
        else str(address)
    )
    return hashlib.sha256(salt + group.encode()).hexdigest()[:16]


def header_shape(headers: Mapping[str, str]) -> str:
    """How the forwarding header looks, as a count only (no addresses), for the log."""
    entries = _entries(headers)
    return f"{FORWARDED} with {len(entries)} entries" if entries else f"no {FORWARDED} header"


@dataclass
class Limiter:
    """Daily caps: one for the whole page, one per visitor when the visitor is known."""

    daily_cap: int
    clock: Callable[[], float] = time.time
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _day: str = ""
    _runs_today: int = 0
    _client_runs: dict[str, int] = field(default_factory=dict)

    def _roll_day(self) -> None:
        today = datetime.fromtimestamp(self.clock(), UTC).date().isoformat()
        if today != self._day:
            self._day, self._runs_today, self._client_runs = today, 0, {}

    def reserve(self, client: str | None) -> tuple[str | None, Callable[[], None]]:
        """Reserve one live check, atomically: (None, refund) when allowed, otherwise (message,
        no-op). The refund gives the run back once, and only on the day it was taken. An
        unknown visitor (None) is held only by the page-wide cap."""
        with self._lock:
            self._roll_day()
            if self._runs_today >= self.daily_cap:
                return DAILY_FULL, _nothing
            used = self._client_runs.get(client, 0) if client else 0
            if client and used >= PER_CLIENT_DAILY:
                return CLIENT_FULL, _nothing
            self._runs_today += 1
            if client:
                self._client_runs = {**self._client_runs, client: used + 1}
            return None, self._refund_for(client, self._day)

    def take_run(self, client: str | None) -> str | None:
        """Reserve one live check. None when allowed; otherwise the message to show."""
        return self.reserve(client)[0]

    def _refund_for(self, client: str | None, day: str) -> Callable[[], None]:
        done = threading.Event()

        def refund() -> None:
            if done.is_set():
                return
            done.set()
            with self._lock:
                self._roll_day()
                if self._day != day:
                    return
                self._runs_today = max(0, self._runs_today - 1)
                if client and self._client_runs.get(client, 0) > 0:
                    self._client_runs = {
                        **self._client_runs,
                        client: self._client_runs[client] - 1,
                    }

        return refund

    @property
    def runs_today(self) -> int:
        """The only usage figure kept: a count, no domains, no visitors."""
        with self._lock:
            self._roll_day()
            return self._runs_today


def _nothing() -> None:
    return None


@dataclass(frozen=True)
class _Entry[T]:
    expires: float
    value: T
    refund: Callable[[], None]
    session: str | None
    owner: str | None


@dataclass
class Tickets[T]:
    """One-use, expiring tickets: the fast check issues one, the slow run redeems it. A ticket
    that expires unused, or is replaced by its session's next one, calls its refund, so the run
    it reserved is given back. A session holds at most one open ticket."""

    clock: Callable[[], float] = time.monotonic
    ttl: float = MAX_TICKET_SECONDS
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _open: dict[str, _Entry[T]] = field(default_factory=dict)

    def _drop(self, gone: set[str]) -> list[Callable[[], None]]:
        """Remove these tickets (caller holds the lock); return their refunds to call."""
        refunds = [entry.refund for key, entry in self._open.items() if key in gone]
        self._open = {k: v for k, v in self._open.items() if k not in gone}
        return refunds

    def _sweep(self) -> list[Callable[[], None]]:
        now = self.clock()
        return self._drop({k for k, v in self._open.items() if v.expires <= now})

    @staticmethod
    def _refund(refunds: list[Callable[[], None]]) -> None:
        for refund in refunds:
            refund()

    def issue(
        self,
        value: T,
        refund: Callable[[], None] = _nothing,
        *,
        session: str | None = None,
        owner: str | None = None,
    ) -> str:
        """A new ticket. Any open ticket of the same session is released and refunded."""
        token = secrets.token_urlsafe(24)
        with self._lock:
            refunds = self._sweep()
            if session:
                refunds += self._drop({k for k, v in self._open.items() if v.session == session})
            entry = _Entry(self.clock() + self.ttl, value, refund, session, owner)
            self._open = {**self._open, token: entry}
        self._refund(refunds)
        return token

    def release(self, session: str | None) -> bool:
        """Release and refund the session's open ticket; whether there was one."""
        if not session:
            return False
        with self._lock:
            refunds = self._sweep()
            mine = {k for k, v in self._open.items() if v.session == session}
            refunds += self._drop(mine)
        self._refund(refunds)
        return bool(mine)

    def held_by(self, owner: str | None) -> bool:
        """Whether this visitor already has a check waiting (never true for an unknown one)."""
        if not owner:
            return False
        with self._lock:
            refunds = self._sweep()
            held = any(entry.owner == owner for entry in self._open.values())
        self._refund(refunds)
        return held

    def waiting(self) -> int:
        """Approved checks still waiting for their turn (expired ones are refunded first)."""
        with self._lock:
            refunds = self._sweep()
            count = len(self._open)
        self._refund(refunds)
        return count

    def peek(self, token: str | None) -> bool:
        """Whether the ticket exists and is unexpired, without using it."""
        if not token:
            return False
        with self._lock:
            refunds = self._sweep()
            found = token in self._open
        self._refund(refunds)
        return found

    def redeem(self, token: str | None) -> T | None:
        """The ticket's value once, if it exists and has not expired; otherwise None."""
        if not token:
            return None
        with self._lock:
            refunds = self._sweep()  # an expired ticket is refunded here, not returned
            entry = self._open.get(token)
            self._open = {k: v for k, v in self._open.items() if k != token}
        self._refund(refunds)
        return None if entry is None else entry.value

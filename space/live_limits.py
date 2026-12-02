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
WRONG_DELAY_S = 1.5  # the wait before a wrong passcode is answered
TICKET_SECONDS = 120  # how long an approved run may wait for its turn to start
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


def passcode_matches(given: str, configured: str) -> bool:
    """Constant-time compare. A configured passcode under MIN_PASSCODE never matches."""
    if len(configured) < MIN_PASSCODE:
        return False
    expected = hashlib.sha256(configured.encode()).digest()
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), expected)


def _address(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(raw.strip().strip("[]"))
    except ValueError:
        return None
    if address.is_private or address.is_loopback or address.is_link_local:
        return None  # a proxy or a local run, not a visitor
    return address


def _entries(headers: Mapping[str, str]) -> list[str]:
    return [entry for entry in headers.get(FORWARDED, "").split(",") if entry.strip()]


def client_key(headers: Mapping[str, str], host: str | None, salt: bytes) -> str | None:
    """A salted hash identifying one visitor, or None when there is no usable identity.

    The rightmost X-Forwarded-For entry is the one the hosting edge appended; entries to its
    left come from the client and can be forged. With no such header the peer address is used,
    unless it is private (the proxy itself). IPv6 addresses are grouped by their /64."""
    entries = _entries(headers)
    address = _address(entries[-1]) if entries else _address(host or "")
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

    def take_run(self, client: str | None) -> str | None:
        """Reserve one live check, atomically. None when allowed; otherwise the message to show.
        An unknown visitor (None) is held only by the page-wide cap."""
        with self._lock:
            self._roll_day()
            if self._runs_today >= self.daily_cap:
                return DAILY_FULL
            used = self._client_runs.get(client, 0) if client else 0
            if client and used >= PER_CLIENT_DAILY:
                return CLIENT_FULL
            self._runs_today += 1
            if client:
                self._client_runs = {**self._client_runs, client: used + 1}
            return None

    @property
    def runs_today(self) -> int:
        """The only usage figure kept: a count, no domains, no visitors."""
        with self._lock:
            self._roll_day()
            return self._runs_today


@dataclass
class Tickets[T]:
    """One-use, short-lived tickets: the fast check issues one, the slow run redeems it."""

    clock: Callable[[], float] = time.monotonic
    ttl: float = TICKET_SECONDS
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _open: dict[str, tuple[float, T]] = field(default_factory=dict)

    def issue(self, value: T) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            now = self.clock()
            live = {k: v for k, v in self._open.items() if v[0] > now}
            self._open = {**live, token: (now + self.ttl, value)}
        return token

    def redeem(self, token: str | None) -> T | None:
        """The ticket's value once, if it exists and has not expired; otherwise None."""
        if not token:
            return None
        with self._lock:
            entry = self._open.get(token)
            self._open = {k: v for k, v in self._open.items() if k != token}
        if entry is None or entry[0] <= self.clock():
            return None
        return entry[1]

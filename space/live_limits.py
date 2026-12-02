"""Server-side limits for the hosted page: the passcode, a lockout after wrong passcodes, and
daily caps on live checks. Everything is in memory and resets when the Space restarts.

A client is identified by a salted hash of its address (`client_id`), never by the address.
"""

import hashlib
import hmac
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

MAX_FAILURES = 5  # wrong passcodes per client per hour before a lockout
LOCK_SECONDS = 3600
PER_CLIENT_DAILY = 5
DEFAULT_DAILY_CAP = 25
DAILY_CAP_RANGE = (1, 200)

WRONG_PASSCODE = "Wrong passcode."
LOCKED = "Too many wrong passcodes. Try again in an hour."
DAILY_FULL = "Today's live checks are used up. Try again tomorrow."
CLIENT_FULL = "You have used your live checks for today. Try again tomorrow."


def daily_cap_from_env(env: Mapping[str, str]) -> int:
    """LIVE_DAILY_CAP, a whole number from 1 to 200; anything else means the default, 25."""
    raw = env.get("LIVE_DAILY_CAP", "").strip()
    low, high = DAILY_CAP_RANGE
    if raw.isdigit() and low <= int(raw) <= high:
        return int(raw)
    return DEFAULT_DAILY_CAP


def client_id(host: str | None, salt: bytes) -> str:
    """A salted, truncated hash of the client's address: enough to count, never reversible."""
    return hashlib.sha256(salt + (host or "").encode()).hexdigest()[:16]


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


@dataclass
class Limiter:
    passcode: str
    daily_cap: int
    clock: Callable[[], float] = time.time
    _failures: dict[str, list[float]] = field(default_factory=dict)
    _locked_until: dict[str, float] = field(default_factory=dict)
    _day: str = ""
    _runs_today: int = 0
    _client_runs: dict[str, int] = field(default_factory=dict)

    def check_passcode(self, client: str, given: str) -> str | None:
        """None when the passcode is right; otherwise the message to show. Five wrong passcodes
        within an hour lock the client out for an hour."""
        now = self.clock()
        if self._locked_until.get(client, 0.0) > now:
            return LOCKED
        if self.passcode and hmac.compare_digest(_digest(given), _digest(self.passcode)):
            return None
        recent = [t for t in self._failures.get(client, []) if now - t < LOCK_SECONDS]
        recent.append(now)
        self._failures[client] = recent
        if len(recent) >= MAX_FAILURES:
            self._locked_until[client] = now + LOCK_SECONDS
            self._failures[client] = []
        return WRONG_PASSCODE

    def _roll_day(self) -> None:
        today = datetime.fromtimestamp(self.clock(), UTC).date().isoformat()
        if today != self._day:
            self._day, self._runs_today, self._client_runs = today, 0, {}

    def take_run(self, client: str) -> str | None:
        """Reserve one live check. None when allowed; otherwise the message to show."""
        self._roll_day()
        if self._runs_today >= self.daily_cap:
            return DAILY_FULL
        if self._client_runs.get(client, 0) >= PER_CLIENT_DAILY:
            return CLIENT_FULL
        self._runs_today += 1
        self._client_runs[client] = self._client_runs.get(client, 0) + 1
        return None

    @property
    def runs_today(self) -> int:
        """The only usage figure kept: a count, no domains, no clients."""
        self._roll_day()
        return self._runs_today

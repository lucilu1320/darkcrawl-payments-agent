"""Settings and the merchant being checked. Keys come from the environment (or `.env`), are
never printed, and every limit has a safe default and a hard bound."""

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_BASE_URL = "https://api.darkcrawl.dev"

HTTP_TIMEOUT_S = 30.0
SNIPPET_CHARS = 400  # most characters of one piece of dark-web text the model ever sees
ANSWER_CHARS = 1500  # most characters of Kipp's answer the model sees
MAX_RESULTS_PER_CALL = 8
MAX_SIGNALS = 40
KIPP_POLL_SECONDS = 120.0
KIPP_POLL_INTERVAL_S = 5.0
MAX_BRANDS = 5

_HOST_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_BRAND_RE = re.compile(r"^[\w][\w .&'-]{0,38}[\w.]$|^[\w]{2}$")


class ConfigError(ValueError):
    """A setting or an input that cannot be used. The message never contains a key."""


def _bounded_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    if not raw.strip().isdigit() or not low <= int(raw) <= high:
        raise ConfigError(f"{name} must be a whole number from {low} to {high}")
    return int(raw)


def _base_url(raw: str) -> str:
    parts = urlsplit(raw.rstrip("/"))
    local = parts.hostname in {"127.0.0.1", "localhost"}
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ConfigError("DARKCRAWL_BASE_URL must be https (http only for localhost)")
    if parts.path or parts.query or parts.username:
        raise ConfigError("DARKCRAWL_BASE_URL must be an origin with no path or credentials")
    return raw.rstrip("/")


@dataclass(frozen=True)
class Settings:
    model: str = DEFAULT_MODEL
    effort: str = "medium"
    base_url: str = DEFAULT_BASE_URL
    max_tool_calls: int = 12
    max_seconds: int = 300
    darkcrawl_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        effort = os.environ.get("MERCHANT_RISK_EFFORT", "medium")
        if effort not in {"low", "medium", "high"}:
            raise ConfigError("MERCHANT_RISK_EFFORT must be low, medium or high")
        return cls(
            model=os.environ.get("MERCHANT_RISK_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
            effort=effort,
            base_url=_base_url(os.environ.get("DARKCRAWL_BASE_URL", DEFAULT_BASE_URL)),
            max_tool_calls=_bounded_int("MERCHANT_RISK_MAX_TOOL_CALLS", 12, 1, 30),
            max_seconds=_bounded_int("MERCHANT_RISK_MAX_SECONDS", 300, 30, 1800),
            darkcrawl_key=os.environ.get("DARKCRAWL_API_KEY") or None,
        )

    def missing_live_keys(self) -> list[str]:
        """Names (never values) of the keys live mode needs and does not have."""
        missing = [] if self.darkcrawl_key else ["DARKCRAWL_API_KEY"]
        return missing if os.environ.get("ANTHROPIC_API_KEY") else [*missing, "ANTHROPIC_API_KEY"]


def _registrable_label(domain: str) -> str:
    parts = domain.split(".")
    return parts[-3] if len(parts) >= 3 and parts[-2] in {"co", "com", "net", "org"} else parts[-2]


@dataclass(frozen=True)
class Target:
    """The merchant asked about: the only company the report may name."""

    domain: str
    brands: tuple[str, ...] = ()

    @classmethod
    def parse(cls, domain: str, brands: list[str] | tuple[str, ...] = ()) -> "Target":
        raw = domain.strip().lower()
        host = urlsplit(raw).hostname if "://" in raw else raw.split("/")[0]
        host = (host or "").removeprefix("www.")
        if not _HOST_RE.match(host):
            raise ConfigError("the domain must be a plain host name such as shopwave.example")
        clean = tuple(dict.fromkeys(b.strip() for b in brands if b.strip()))
        if len(clean) > MAX_BRANDS:
            raise ConfigError(f"at most {MAX_BRANDS} brand names")
        for brand in clean:
            if not _BRAND_RE.match(brand):
                raise ConfigError("a brand name is 2 to 40 letters, digits, spaces or .&'-")
        return cls(domain=host, brands=clean)

    @property
    def label(self) -> str:
        """`shopwave` for `shopwave.example`: the word a lookalike domain or a post would use."""
        return _registrable_label(self.domain)

    @property
    def terms(self) -> tuple[str, ...]:
        """Lower-case words that identify the merchant in a query or a text."""
        return tuple(dict.fromkeys([self.domain, self.label, *(b.lower() for b in self.brands)]))

    @property
    def display_name(self) -> str:
        return self.brands[0] if self.brands else self.domain

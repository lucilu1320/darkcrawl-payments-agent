"""Settings and the merchant being checked. Keys come from the environment (or `.env`), are
never printed, and every limit has a safe default and a hard bound."""

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from publicsuffixlist import PublicSuffixList

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_BASE_URL = "https://api.darkcrawl.dev"

HTTP_TIMEOUT_S = 30.0
SNIPPET_CHARS = 400  # most characters of one piece of dark-web text the model ever sees
ANSWER_CHARS = 1500  # most characters of Kipp's answer the model sees
MAX_RESULTS_PER_CALL = 8
MAX_SIGNALS = 40
KIPP_POLL_SECONDS = 120.0
KIPP_POLL_INTERVAL_S = 5.0
ANALYSIS_SECONDS = 240.0  # time for classification and the summary after research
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
    max_tool_calls: int = 24  # baseline calls count toward it; the model keeps at least 8
    max_seconds: int = 300
    fallback: bool | None = None  # None: on for models that take it (llm.supports_fallback)
    thinking: bool | None = None  # None: on for models that take adaptive thinking
    darkcrawl_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        effort = os.environ.get("PAYMENTS_AGENT_EFFORT", "medium")
        if effort not in {"low", "medium", "high"}:
            raise ConfigError("PAYMENTS_AGENT_EFFORT must be low, medium or high")
        fallback = os.environ.get("PAYMENTS_AGENT_FALLBACK", "auto").strip().lower()
        if fallback not in {"auto", "on", "off"}:
            raise ConfigError("PAYMENTS_AGENT_FALLBACK must be auto, on or off")
        thinking = os.environ.get("PAYMENTS_AGENT_THINKING", "auto").strip().lower()
        if thinking not in {"auto", "on", "off"}:
            raise ConfigError("PAYMENTS_AGENT_THINKING must be auto, on or off")
        return cls(
            fallback=None if fallback == "auto" else fallback == "on",
            thinking=None if thinking == "auto" else thinking == "on",
            model=os.environ.get("PAYMENTS_AGENT_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
            effort=effort,
            base_url=_base_url(os.environ.get("DARKCRAWL_BASE_URL", DEFAULT_BASE_URL)),
            max_tool_calls=_bounded_int("PAYMENTS_AGENT_MAX_TOOL_CALLS", 24, 1, 40),
            max_seconds=_bounded_int("PAYMENTS_AGENT_MAX_SECONDS", 300, 30, 1800),
            darkcrawl_key=os.environ.get("DARKCRAWL_API_KEY") or None,
        )

    def missing_live_keys(self) -> list[str]:
        """Names (never values) of the keys live mode needs and does not have."""
        missing = [] if self.darkcrawl_key else ["DARKCRAWL_API_KEY"]
        return missing if os.environ.get("ANTHROPIC_API_KEY") else [*missing, "ANTHROPIC_API_KEY"]


MIN_LABEL = 4
RUN_TOGETHER_MIN = 5
MIN_BRAND = 3


def host_of(value: str) -> str:
    """`https://www.Shopwave.example:443/x` -> `shopwave.example`; empty when not a host name."""
    raw = value.strip().lower()
    if "@" in raw:
        return ""  # user info (`evil.example@shopwave.example`) is never a host we trust
    host = urlsplit(raw if "://" in raw else f"//{raw}").hostname or ""
    host = host.removeprefix("www.")
    return host if _HOST_RE.match(host) else ""


_PSL = PublicSuffixList()  # the bundled snapshot, ICANN and PRIVATE sections; no network


def registrable(host: str) -> str:
    """The registrable part of a host by the Public Suffix List, private section included:
    `pay.shopwave.example` -> `shopwave.example`, but `mystore.myshopify.com` stays
    `mystore.myshopify.com`, because each store on a shared platform is its own site.
    Empty for a bare public suffix such as `myshopify.com`."""
    return str(_PSL.privatesuffix(host) or "")


def _term_re(term: str) -> re.Pattern[str]:
    tail = r"(?![a-z0-9])(?!\.[a-z0-9])" if "." in term else r"(?![a-z0-9])"
    return re.compile(rf"(?<![a-z0-9]){re.escape(term)}{tail}")


@dataclass(frozen=True)
class Target:
    """The merchant asked about: the only company the report may name."""

    domain: str
    brands: tuple[str, ...] = ()

    @classmethod
    def parse(cls, domain: str, brands: list[str] | tuple[str, ...] = ()) -> "Target":
        host = host_of(domain)
        if not host:
            raise ConfigError("the domain must be a plain host name such as shopwave.example")
        clean = tuple(dict.fromkeys(b.strip() for b in brands if b.strip()))
        if len(clean) > MAX_BRANDS:
            raise ConfigError(f"at most {MAX_BRANDS} brand names")
        for brand in clean:
            if not _BRAND_RE.match(brand) or len(brand) < MIN_BRAND:
                raise ConfigError("a brand name is 3 to 40 letters, digits, spaces or .&'-")
        target = cls(domain=host, brands=clean)
        if not target.registrable:
            raise ConfigError(
                f"{host} is a shared platform's suffix; give the store's own address, "
                "such as mystore." + host
            )
        if len(target.label) < MIN_LABEL and not clean:
            raise ConfigError(
                f"the name {target.label!r} is too short to search on its own; "
                "add the merchant's brand with --brand"
            )
        return target

    @property
    def registrable(self) -> str:
        return registrable(self.domain)

    @property
    def label(self) -> str:
        """`shopwave` for `shopwave.example`: the word a lookalike domain or a post would use."""
        return self.registrable.split(".")[0]

    @property
    def terms(self) -> tuple[str, ...]:
        """Lower-case words that identify the merchant. A label under 4 letters is left out."""
        label = [self.label] if len(self.label) >= MIN_LABEL else []
        brands = [b.lower() for b in self.brands]
        return tuple(dict.fromkeys([self.domain, self.registrable, *label, *brands]))

    def mentions(self, text: str) -> bool:
        """True when a term appears as a whole word (`shopwave`, not `myshopwaveclone`)."""
        lower = text.lower()
        return any(_term_re(term).search(lower) for term in self.terms)

    def mention_spans(self, text: str) -> list[tuple[int, int]]:
        """Where the merchant's terms appear as whole words (positions in lower-cased text)."""
        lower = text.lower()
        return sorted({m.span() for term in self.terms for m in _term_re(term).finditer(lower)})

    def owns(self, host: str) -> bool:
        """The merchant's own domain or one of its subdomains (never another store on the
        same shared platform)."""
        clean = host_of(host)
        return bool(clean) and registrable(clean) == self.registrable

    def imitates(self, host: str) -> bool:
        """A domain that is not the merchant's but carries its name as its own token
        (`shopwave-pay.example`, not `myshopwave.example`)."""
        clean = host_of(host)
        if not clean or self.owns(clean):
            return False
        tokens = set(re.split(r"[.-]", clean))
        names = {t.replace(" ", "") for t in self.terms if "." not in t}
        if any(len(n) >= MIN_LABEL and n in tokens for n in names):
            return True
        # Run together (`shopwavepay`, `myshopwave`): only for names long enough to be telling.
        return any(
            len(n) >= RUN_TOGETHER_MIN and (t.startswith(n) or t.endswith(n))
            for n in names
            for t in tokens
        )

    @property
    def display_name(self) -> str:
        return self.brands[0] if self.brands else self.domain

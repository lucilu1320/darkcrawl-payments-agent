"""Typed client for the DarkCrawl routes a company key may call, and only those.

Shapes follow DarkCrawl's README (Leak library, Search stored captures, Search onion services,
/v2/agent). Response models ignore fields this tool does not use, so a new field upstream never
breaks a run. Errors carry DarkCrawl's code and status, never the key.
"""

import json
import random
import re
import time
from collections.abc import Callable
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from payments_agent.config import HTTP_TIMEOUT_S

MAX_BODY_BYTES = 5_000_000
RETRY_STATUSES = {429, 503}
MAX_RETRY_WAIT_S = 10.0
_JOB_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


class DarkCrawlError(Exception):
    def __init__(self, message: str, *, status: int | None = None, code: str = "ERROR") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class Fact(_Model):
    value: str | None = None
    source: str | None = None


class LeakSite(_Model):
    host: str | None = None
    listing_url: str | None = None
    site_status: str | None = None


class Match(_Model):
    how: str = ""
    confidence: str = "low"


class PostedAt(_Model):
    value: str | None = None
    source: str | None = None


class TimeLeft(_Model):
    seconds: int = 0
    text: str = ""


class LeakListing(_Model):
    victim: str = ""
    anonymous: bool = False
    group: str = ""
    status: str = "unknown"
    claim: str = "unverified threat-actor claim"
    posted_at: PostedAt | None = None
    first_seen_by_dark_crawl: str | None = None
    leak_sites: list[LeakSite] = []
    facts: dict[str, list[Fact]] = {}
    notes: list[str] = []
    match: Match | None = None
    time_left: TimeLeft | None = None

    def fact(self, name: str) -> str | None:
        values = [f.value for f in self.facts.get(name, []) if f.value]
        return values[0] if values else None


class LeakAnswer(_Model):
    checked_at: str = ""
    found: bool = False
    listings: list[LeakListing] = []
    guidance: str = ""
    not_found_means: str | None = None
    source: list[str] = []


class CaptureHit(_Model):
    capture_id: str
    url: str = ""
    title: str = ""
    snippet: str = ""
    host: str = ""
    fetched_at: str = ""


class MessageHit(_Model):
    message_id: int
    channel_id: str | int = ""
    channel: str = ""
    url: str = ""
    title: str = ""
    snippet: str = ""
    posted_at: str = ""


class FindReply(_Model):
    results: list[dict[str, Any]] = []
    truncated: bool = False
    warning: str | None = None


class WebResult(_Model):
    url: str = ""
    title: str = ""
    description: str = ""
    capture_id: str | None = None
    fetched_at: str | None = None


class _WebData(_Model):
    web: list[WebResult] = []


class SearchReply(_Model):
    success: bool = True
    data: _WebData = _WebData()
    warning: str | None = None


class AgentStart(_Model):
    success: bool = True
    id: str


class AgentSource(_Model):
    n: int = 0
    url: str = ""
    scrape_id: str | None = None
    fetched_at: str | None = None
    title: str = ""


class AgentStatus(_Model):
    success: bool = True
    status: Literal["processing", "completed", "failed"] = "processing"
    data: dict[str, Any] | None = None
    error: str | None = None
    sources: list[AgentSource] = []


_CODE_RE = re.compile(r"^[A-Z][A-Z_]{1,39}$")


class DarkCrawlAccessError(DarkCrawlError):
    """The key or the account cannot be used (401, 402, or an account-level 403). A run must
    stop here: every later call would fail the same way, and a report built on nothing would
    read as "nothing found"."""


# 403 codes about a single request's content, not about the key or the account
_CONTENT_403 = {"BLOCKLISTED", "POLICY_FORBIDDEN", "SCRAPE_PROMPT_INJECTION_DETECTED"}


def _access_error(status: int, code: str) -> DarkCrawlAccessError:
    if status == 401:
        message = (
            "DarkCrawl refused the API key (HTTP 401): check DARKCRAWL_API_KEY and that this "
            "key may call the public API"
        )
    elif status == 402:
        message = f"DarkCrawl refused the call (HTTP 402 {code}): the plan's limit is used up"
    else:
        message = f"DarkCrawl refused access (HTTP 403 {code}): check the account and its plan"
    return DarkCrawlAccessError(message, status=status, code=code)


def _error_from(status: int, body: bytes) -> DarkCrawlError:
    """DarkCrawl's status and error code only. The envelope's free-text `error` is never kept:
    it can carry text from a page, and this message reaches the model and the report."""
    if status == 401:
        return _access_error(401, "UNAUTHORIZED")
    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = None
    raw = str(parsed.get("code", "")) if isinstance(parsed, dict) else ""
    code = raw if _CODE_RE.match(raw) else "HTTP_ERROR"
    if status == 402 or (status == 403 and code not in _CONTENT_403):
        return _access_error(status, code)
    return DarkCrawlError(f"DarkCrawl answered HTTP {status} {code}", status=status, code=code)


def _retry_after(headers: httpx.Headers) -> float:
    raw = headers.get("Retry-After", "")
    base = float(raw) if raw.strip().isdigit() else 1.0
    return min(base, MAX_RETRY_WAIT_S) + random.uniform(0.0, 0.5)


class DarkCrawlClient:
    """Read-only calls to DarkCrawl. Every call has a timeout bounded by the run's deadline,
    one retry with backoff on 429/503, and a byte cap enforced while the body streams in."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = HTTP_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
        deadline: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.deadline = deadline
        self.sleep = sleep
        self.monotonic = monotonic
        self._http = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            transport=transport,
            follow_redirects=False,
        )

    def __enter__(self) -> "DarkCrawlClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _time_left(self) -> float:
        if self.deadline is None:
            return self.timeout
        left = min(self.timeout, self.deadline - self.monotonic())
        if left <= 0:
            raise DarkCrawlError("the run's time limit was reached", code="TIME_LIMIT")
        return left

    def _send(self, method: str, path: str, **kwargs: Any) -> tuple[int, httpx.Headers, bytes]:
        try:
            limit = self._time_left()
            started = self.monotonic()
            with self._http.stream(method, path, timeout=limit, **kwargs) as response:
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    if self.monotonic() - started > limit:  # a slow drip still ends in time
                        raise DarkCrawlError("DarkCrawl's answer took too long", code="TIMEOUT")
                    size += len(chunk)
                    if size > MAX_BODY_BYTES:
                        raise DarkCrawlError("DarkCrawl's answer was too large", code="TOO_LARGE")
                    chunks.append(chunk)
                return response.status_code, response.headers, b"".join(chunks)
        except httpx.TimeoutException as exc:
            raise DarkCrawlError("DarkCrawl did not answer in time", code="TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise DarkCrawlError("DarkCrawl could not be reached", code="UNREACHABLE") from exc

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        status, headers, body = self._send(method, path, **kwargs)
        if status in RETRY_STATUSES:
            wait = _retry_after(headers)
            fits = self.deadline is None or self.monotonic() + wait + 1.0 < self.deadline
            if fits:
                self.sleep(wait)
                status, headers, body = self._send(method, path, **kwargs)
        if status != 200:
            raise _error_from(status, body)
        try:
            return json.loads(body)
        except ValueError as exc:
            raise DarkCrawlError("DarkCrawl's answer was not JSON", code="BAD_RESPONSE") from exc

    def _parse[M: BaseModel](self, model: type[M], body: Any) -> M:
        try:
            return model.model_validate(body)
        except ValidationError as exc:
            raise DarkCrawlError(
                "DarkCrawl's answer had an unexpected shape", code="BAD_RESPONSE"
            ) from exc

    def leaks_check(self, q: str, *, min_confidence: str = "medium", limit: int = 10) -> LeakAnswer:
        params = {"q": q, "minConfidence": min_confidence, "limit": limit}
        return self._parse(
            LeakAnswer, self._call("GET", "/darkcrawl/v1/leaks/check", params=params)
        )

    def leaks_recent(self, *, days: int = 7, limit: int = 50) -> LeakAnswer:
        params = {"days": days, "limit": limit}
        return self._parse(
            LeakAnswer, self._call("GET", "/darkcrawl/v1/leaks/recent", params=params)
        )

    def leaks_countdowns(self, *, within_hours: int = 168, limit: int = 50) -> LeakAnswer:
        params = {"withinHours": within_hours, "limit": limit}
        body = self._call("GET", "/darkcrawl/v1/leaks/countdowns", params=params)
        return self._parse(LeakAnswer, body)

    def search_captures(
        self, q: str, *, source: Literal["pages", "telegram"] = "pages", limit: int = 8
    ) -> list[CaptureHit] | list[MessageHit]:
        params: dict[str, Any] = {"q": q, "limit": limit}
        if source == "telegram":
            params["source"] = "telegram"
        reply = self._parse(FindReply, self._call("GET", "/darkcrawl/v1/search", params=params))
        if source == "telegram":
            return [self._parse(MessageHit, r) for r in reply.results]
        return [self._parse(CaptureHit, r) for r in reply.results]

    def search(self, query: str, *, limit: int = 8) -> SearchReply:
        body = {"query": query, "limit": limit}
        return self._parse(SearchReply, self._call("POST", "/v2/search", json=body))

    def start_agent(self, prompt: str) -> AgentStart:
        return self._parse(AgentStart, self._call("POST", "/v2/agent", json={"prompt": prompt}))

    def _job(self, job_id: str) -> str:
        if not _JOB_ID_RE.match(job_id):
            raise DarkCrawlError("DarkCrawl returned an unusable agent job id", code="BAD_RESPONSE")
        return f"/v2/agent/{job_id}"

    def agent_status(self, job_id: str) -> AgentStatus:
        return self._parse(AgentStatus, self._call("GET", self._job(job_id)))

    def cancel_agent(self, job_id: str) -> None:
        """Stop a Kipp job this run gave up on, so it spends nothing more."""
        self._call("DELETE", self._job(job_id))

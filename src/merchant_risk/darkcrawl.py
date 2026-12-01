"""Typed client for the DarkCrawl routes a company key may call, and only those.

Shapes follow DarkCrawl's README (Leak library, Search stored captures, Search onion services,
/v2/agent). Response models ignore fields this tool does not use, so a new field upstream never
breaks a run. Errors carry DarkCrawl's code and status, never the key.
"""

import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from merchant_risk.config import HTTP_TIMEOUT_S

MAX_BODY_BYTES = 5_000_000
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


def _error_from(response: httpx.Response) -> DarkCrawlError:
    """DarkCrawl's status and error code only. The envelope's free-text `error` is never kept:
    it can carry text from a page, and this message reaches the model and the report."""
    status = response.status_code
    if status == 401:
        return DarkCrawlError("DarkCrawl refused the API key", status=401, code="UNAUTHORIZED")
    try:
        body = response.json()
    except ValueError:
        body = None
    raw = str(body.get("code", "")) if isinstance(body, dict) else ""
    code = raw if _CODE_RE.match(raw) else "HTTP_ERROR"
    return DarkCrawlError(f"DarkCrawl answered HTTP {status} {code}", status=status, code=code)


class DarkCrawlClient:
    """Read-only calls to DarkCrawl. One `httpx.Client`, a timeout on every call."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = HTTP_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        )

    def __enter__(self) -> "DarkCrawlClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def capture_ref(self, capture_id: str) -> str:
        return f"{self.base_url}/darkcrawl/v1/captures/{capture_id}"

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise DarkCrawlError("DarkCrawl did not answer in time", code="TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise DarkCrawlError("DarkCrawl could not be reached", code="UNREACHABLE") from exc
        if response.status_code != 200:
            raise _error_from(response)
        if len(response.content) > MAX_BODY_BYTES:
            raise DarkCrawlError("DarkCrawl's answer was too large", code="TOO_LARGE")
        try:
            return response.json()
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

    def agent_status(self, job_id: str) -> AgentStatus:
        if not _JOB_ID_RE.match(job_id):
            raise DarkCrawlError("DarkCrawl returned an unusable agent job id", code="BAD_RESPONSE")
        return self._parse(AgentStatus, self._call("GET", f"/v2/agent/{job_id}"))

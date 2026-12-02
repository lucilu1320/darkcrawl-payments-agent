"""Recorded DarkCrawl responses for the made-up merchant `shopwave.example`.

`fixture_transport()` answers like the hosted API for the routes this tool uses, from the JSON
files in `demo_data/darkcrawl/`. Every name, address and number in them is synthetic. Demo mode
and the tests drive the real `DarkCrawlClient` through it, so no request leaves the machine.
"""

import json
from importlib.resources import files
from typing import Any

import httpx

DEMO_KEY = "demo-key-not-a-secret"
DEMO_DOMAIN = "shopwave.example"
DEMO_BASE_URL = "https://api.darkcrawl.dev"

_EMPTY_LEAKS: dict[str, Any] = {
    "checkedAt": "2026-12-01T09:00:00+00:00",
    "found": False,
    "listings": [],
    "notFoundMeans": "Not seen on the leak sites DarkCrawl tracks. "
    "This is not a statement that the company is safe.",
    "guidance": "Listings are threat actors' unverified claims.",
    "source": ["RansomLook (CC BY 4.0)", "DarkCrawl capture"],
}


def load_fixture(name: str) -> Any:
    path = files("payments_agent").joinpath("demo_data", "darkcrawl", name)
    return json.loads(path.read_text(encoding="utf-8"))


def _error(status: int, code: str, message: str) -> httpx.Response:
    body = {"success": False, "code": code, "error": message}
    return httpx.Response(status, json=body)


def _search_file(q: str, source: str) -> str:
    text = q.lower()
    if "shopwave" not in text:
        return "search_empty.json"
    if source == "telegram":
        return "search_telegram.json"
    return "search_pages_domain.json" if DEMO_DOMAIN in text else "search_pages_brand.json"


def _route(request: httpx.Request) -> httpx.Response:
    path, params = request.url.path, request.url.params
    if path == "/darkcrawl/v1/leaks/check":
        found = params.get("q", "").strip().lower() in {DEMO_DOMAIN, "shopwave"}
        return httpx.Response(200, json=load_fixture("leaks_check.json") if found else _EMPTY_LEAKS)
    if path == "/darkcrawl/v1/leaks/recent":
        return httpx.Response(200, json=load_fixture("leaks_recent.json"))
    if path == "/darkcrawl/v1/leaks/countdowns":
        return httpx.Response(200, json=load_fixture("leaks_countdowns.json"))
    if path == "/darkcrawl/v1/search":
        name = _search_file(params.get("q", ""), params.get("source", "pages"))
        return httpx.Response(200, json=load_fixture(name))
    if path == "/v2/search" and request.method == "POST":
        query = str(json.loads(request.content).get("query", ""))
        empty = {"success": True, "data": {"web": []}}
        body = load_fixture("v2_search.json") if "shopwave" in query.lower() else empty
        return httpx.Response(200, json=body)
    if path == "/v2/agent" and request.method == "POST":
        return httpx.Response(200, json=load_fixture("agent_start.json"))
    if path.startswith("/v2/agent/") and request.method == "DELETE":
        return httpx.Response(200, json={"success": True})
    if path.startswith("/v2/agent/") and request.method == "GET":
        return httpx.Response(200, json=load_fixture("agent_status.json"))
    return _error(404, "NOT_FOUND", "Not found")


def _handler(request: httpx.Request) -> httpx.Response:
    if request.headers.get("Authorization") != f"Bearer {DEMO_KEY}":
        return _error(401, "UNAUTHORIZED", "Unauthorized")
    return _route(request)


def fixture_transport() -> httpx.MockTransport:
    return httpx.MockTransport(_handler)

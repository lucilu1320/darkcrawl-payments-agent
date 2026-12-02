"""The typed DarkCrawl client against recorded responses."""

from typing import Any

import httpx
import pytest

from payments_agent.darkcrawl import CaptureHit, DarkCrawlClient, DarkCrawlError, MessageHit
from payments_agent.fixtures import DEMO_BASE_URL, DEMO_KEY, fixture_transport


@pytest.fixture
def client() -> DarkCrawlClient:
    return DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=fixture_transport())


def test_leaks_check_parses_the_listing(client: DarkCrawlClient) -> None:
    answer = client.leaks_check("shopwave.example")
    assert answer.found
    listing = answer.listings[0]
    assert listing.group == "umbra-demo"
    assert listing.claim == "unverified threat-actor claim"
    assert listing.match is not None and listing.match.how == "domain"
    assert listing.match.confidence == "high"
    assert listing.fact("deadline") == "2026-12-04T00:00:00+00:00"
    assert listing.leak_sites[0].listing_url
    assert listing.first_seen_by_dark_crawl == "2026-11-27T15:00:00+00:00"


def test_leaks_check_not_found(client: DarkCrawlClient) -> None:
    answer = client.leaks_check("other.example")
    assert not answer.found and answer.listings == []
    assert answer.not_found_means and "not a statement" in answer.not_found_means


def test_recent_and_countdowns(client: DarkCrawlClient) -> None:
    assert len(client.leaks_recent().listings) == 5
    countdowns = client.leaks_countdowns()
    assert countdowns.listings[0].time_left is not None
    assert countdowns.listings[0].time_left.text == "2d 15h"


def test_search_captures_pages_and_telegram(client: DarkCrawlClient) -> None:
    pages = client.search_captures("shopwave.example")
    assert pages and all(isinstance(h, CaptureHit) for h in pages)
    assert isinstance(pages[0], CaptureHit) and pages[0].capture_id.startswith("01K")
    messages = client.search_captures("shopwave.example", source="telegram")
    assert messages and isinstance(messages[0], MessageHit)
    assert messages[0].message_id == 4180


def test_v2_search_keeps_capture_ids(client: DarkCrawlClient) -> None:
    reply = client.search("shopwave checkout phishing")
    assert reply.data.web[0].capture_id
    assert reply.data.web[1].capture_id is None


def test_agent_start_and_status(client: DarkCrawlClient) -> None:
    job = client.start_agent("When was the shopwave.example batch posted?")
    status = client.agent_status(job.id)
    assert status.status == "completed"
    assert status.data and "answer" in status.data
    assert status.sources[0].scrape_id


def test_requests_send_the_bearer_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": []})

    DarkCrawlClient(
        "https://api.example", "k1", transport=httpx.MockTransport(handler)
    ).search_captures("x")
    assert seen[0].headers["Authorization"] == "Bearer k1"
    assert seen[0].url.path == "/darkcrawl/v1/search"


def test_wrong_key_is_a_401_error_without_the_key() -> None:
    client = DarkCrawlClient(DEMO_BASE_URL, "wrong-secret", transport=fixture_transport())
    with pytest.raises(DarkCrawlError) as info:
        client.leaks_recent()
    assert info.value.status == 401
    assert "wrong-secret" not in str(info.value)


def test_error_envelope_is_read() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            402, json={"success": False, "code": "QUOTA_EXCEEDED", "error": "limit"}
        )

    client = DarkCrawlClient("https://api.example", "k", transport=httpx.MockTransport(handler))
    with pytest.raises(DarkCrawlError) as info:
        client.leaks_check("shopwave.example")
    assert info.value.code == "QUOTA_EXCEEDED" and info.value.status == 402


def test_timeouts_and_bad_bodies_become_client_errors() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def garbage(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    def wrong_shape(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": "nope"})

    for handler, code in (
        (slow, "TIMEOUT"),
        (garbage, "BAD_RESPONSE"),
        (wrong_shape, "BAD_RESPONSE"),
    ):
        client = DarkCrawlClient("https://api.example", "k", transport=httpx.MockTransport(handler))
        with pytest.raises(DarkCrawlError) as info:
            client.search_captures("shopwave")
        assert info.value.code == code


def test_a_hostile_job_id_is_refused(client: DarkCrawlClient) -> None:
    with pytest.raises(DarkCrawlError):
        client.agent_status("../../admin")


def _clocked(
    handler: Any, start: float = 0.0, deadline: float | None = None
) -> tuple[DarkCrawlClient, list[float]]:
    slept: list[float] = []
    now = [start]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    client = DarkCrawlClient(
        "https://api.example",
        "k",
        transport=httpx.MockTransport(handler),
        sleep=sleep,
        monotonic=lambda: now[0],
        deadline=deadline,
    )
    return client, slept


def test_one_retry_on_429_honours_retry_after() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "3"}, json={"code": "RATE_LIMITED"})
        return httpx.Response(200, json={"results": []})

    client, slept = _clocked(handler)
    assert client.search_captures("shopwave") == []
    assert len(calls) == 2 and 3.0 <= slept[0] <= 3.5


def test_a_second_503_is_an_error_and_no_retry_past_the_deadline() -> None:
    def busy(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"code": "SEARCH_UNAVAILABLE"})

    client, slept = _clocked(busy)
    with pytest.raises(DarkCrawlError) as info:
        client.search_captures("shopwave")
    assert info.value.code == "SEARCH_UNAVAILABLE" and len(slept) == 1
    late, slept_late = _clocked(busy, start=99.0, deadline=100.0)
    with pytest.raises(DarkCrawlError):
        late.search_captures("shopwave")
    assert slept_late == []


def test_no_call_after_the_deadline() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(1)
        return httpx.Response(200, json={"results": []})

    client, _ = _clocked(handler, start=50.0, deadline=40.0)
    with pytest.raises(DarkCrawlError) as info:
        client.search_captures("shopwave")
    assert info.value.code == "TIME_LIMIT" and seen == []


def test_an_oversized_body_is_refused_while_streaming() -> None:
    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"[" + b"0," * 3_000_000 + b"0]")

    client, _ = _clocked(huge)
    with pytest.raises(DarkCrawlError) as info:
        client.search_captures("shopwave")
    assert info.value.code == "TOO_LARGE"


def test_cancel_agent_sends_delete(client: DarkCrawlClient) -> None:
    client.cancel_agent("01KB7Z9V0DEMOJOB000000001A")


def test_a_slow_drip_body_cannot_outlive_the_deadline() -> None:
    now = [0.0]

    class Drip(httpx.SyncByteStream):
        def __iter__(self) -> Any:
            for _ in range(100):
                now[0] += 5.0
                yield b" "

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Drip())

    client = DarkCrawlClient(
        "https://api.example",
        "k",
        transport=httpx.MockTransport(handler),
        monotonic=lambda: now[0],
        deadline=60.0,
    )
    with pytest.raises(DarkCrawlError) as info:
        client.search_captures("shopwave")
    assert info.value.code in {"TIME_LIMIT", "TIMEOUT"} and now[0] <= 70.0

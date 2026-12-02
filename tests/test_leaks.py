"""Leak-listing attribution: only the merchant's own names are sent, and a listing is kept only
when its website, a domain match or its exact name ties it to the merchant."""

import json
from typing import Any

import httpx
import pytest

from payments_agent.config import Target
from payments_agent.fixtures import fixture_transport
from tests.test_tools import _executor


def _listing(
    site: str | None,
    victim: str = "ShopWave Retail Pvt Ltd",
    how: str = "domain",
    confidence: str = "high",
) -> Any:
    from payments_agent.darkcrawl import LeakListing

    facts = {"website": [{"value": site, "source": "ransomlook"}]} if site else {}
    return LeakListing.model_validate(
        {
            "victim": victim,
            "group": "g",
            "facts": facts,
            "match": {"how": how, "confidence": confidence},
        }
    )


@pytest.mark.parametrize(
    "site",
    [
        "https://shopwave.example/",
        "shopwave.example/",
        "SHOPWAVE.EXAMPLE",
        "shop.shopwave.example",
        "http://www.shopwave.example:443/about",
    ],
)
def test_website_facts_compare_by_registrable_host(site: str) -> None:
    from payments_agent.leakview import listing_names_merchant

    assert listing_names_merchant(_listing(site), Target.parse("shopwave.example", ["ShopWave"]))


def test_a_subdomain_merchant_matches_its_registrable_domain() -> None:
    from payments_agent.leakview import listing_names_merchant

    assert listing_names_merchant(
        _listing("shopwave.example"), Target.parse("pay.shopwave.example")
    )


def test_a_domain_match_for_the_merchants_own_query_is_kept() -> None:
    from payments_agent.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="SW Retail Group")
    assert listing_names_merchant(listing, target, "shopwave.example")
    assert not listing_names_merchant(listing, target, "shopwave")
    assert not listing_names_merchant(
        _listing(None, victim="SW Retail", confidence="medium"), target, "shopwave.example"
    )


def test_another_website_is_still_another_company() -> None:
    from payments_agent.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    assert not listing_names_merchant(_listing("wavelogistics.example", victim="ShopWave"), target)


@pytest.mark.parametrize(
    "query",
    [
        "evil.example@shopwave.example",
        "https://shopwave.example.evil.example/",
        "shopwave.example/path",
        "shopwave.example:8443",
        "shopwave.example.evil.example",
        "ShopWave Logistics",
    ],
)
def test_leak_checks_only_send_the_merchants_own_names(query: str) -> None:
    seen: list[httpx.Request] = []
    inner = fixture_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return inner.handle_request(request)

    ex = _executor(httpx.MockTransport(handler))
    outcome = ex.run("check_leak_sites", {"query": query, "min_confidence": "medium"})
    assert outcome.is_error and ex.store.signals == [] and seen == []


def test_leak_check_sends_exactly_the_normalised_name() -> None:
    seen: list[httpx.Request] = []
    inner = fixture_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return inner.handle_request(request)

    ex = _executor(httpx.MockTransport(handler))
    ex.run("check_leak_sites", {"query": "  ShopWave.EXAMPLE ", "min_confidence": "medium"})
    assert seen[0].url.params["q"] == "shopwave.example"
    assert len(ex.store.signals) == 1


def test_attribution_never_trusts_a_crafted_query() -> None:
    from payments_agent.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="Other Corp")
    for query in ("evil.example@shopwave.example", "https://shopwave.example.evil.example/"):
        assert not listing_names_merchant(listing, target, query)


def test_telegram_sources_show_a_channel_id_unless_it_names_the_merchant() -> None:
    from payments_agent.signals import telegram_ref

    target = Target.parse("shopwave.example", ["ShopWave"])
    assert (
        telegram_ref("demo-cards-channel", "7", 4180, target)
        == "Telegram channel id 7, message 4180"
    )
    assert telegram_ref("shopwave_deals", "9", 5, target) == "Telegram @shopwave_deals, message 5"


def test_a_victim_with_userinfo_is_not_the_merchant() -> None:
    from payments_agent.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="evil.example@shopwave.example", how="exact")
    assert not listing_names_merchant(listing, target, "shopwave")


def test_leak_listings_record_how_they_were_matched() -> None:
    from payments_agent.leakview import listing_basis

    target = Target.parse("shopwave.example", ["ShopWave"])
    assert listing_basis(_listing("shopwave.example"), target) == "website"
    assert listing_basis(_listing(None, victim="X"), target, "shopwave.example") == "domain"
    assert listing_basis(_listing(None, victim="ShopWave Ltd", how="exact"), target) == "name"
    assert listing_basis(_listing("other.example"), target) is None


def _leak_world(listing_victim: str = "ShopWave", website: bool = False) -> Any:
    from payments_agent.fixtures import load_fixture

    check = load_fixture("leaks_check.json")
    countdowns = load_fixture("leaks_countdowns.json")
    for body in (check, countdowns):
        body["listings"] = body["listings"][:1]
        body["listings"][0]["victim"] = listing_victim
        if not website:
            body["listings"][0]["facts"].pop("website", None)
    countdowns["listings"][0]["postedAt"] = check["listings"][0]["postedAt"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/darkcrawl/v1/leaks/check":
            body = json.loads(json.dumps(check))
            query = request.url.params["q"]
            how = "domain" if "." in query else "exact"
            body["listings"][0]["match"] = {"how": how, "confidence": "high"}
            return httpx.Response(200, json=body)
        if request.url.path == "/darkcrawl/v1/leaks/countdowns":
            return httpx.Response(200, json=countdowns)
        return fixture_transport().handle_request(request)

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    "order", [["shopwave", "shopwave.example"], ["shopwave.example", "shopwave"]]
)
def test_the_strongest_basis_wins_whatever_the_call_order(order: list[str]) -> None:
    from payments_agent.classify import classify
    from payments_agent.risk import risk_level

    ex = _executor(_leak_world())
    for query in order:
        ex.run("check_leak_sites", {"query": query, "min_confidence": "medium"})
    listings = [s for s in ex.store.signals if s.kind == "leak_listing"]
    assert [s.facts.get("basis") for s in listings] == ["domain"]
    findings = classify(listings, Target.parse("shopwave.example", ["ShopWave"])).findings
    assert risk_level(findings).value == "high"


def test_a_countdown_listing_is_upgraded_by_a_later_domain_check() -> None:
    ex = _executor(_leak_world())
    ex.run("leak_site_context", {"kind": "countdowns"})
    assert [s.facts.get("basis") for s in ex.store.signals] == ["name"]
    ex.run("check_leak_sites", {"query": "shopwave.example", "min_confidence": "medium"})
    assert [s.facts.get("basis") for s in ex.store.signals] == ["domain"]

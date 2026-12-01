"""Leak-listing attribution: only the merchant's own names are sent, and a listing is kept only
when its website, a domain match or its exact name ties it to the merchant."""

from typing import Any

import httpx
import pytest

from merchant_risk.config import Target
from merchant_risk.fixtures import fixture_transport
from tests.test_tools import _executor


def _listing(
    site: str | None,
    victim: str = "ShopWave Retail Pvt Ltd",
    how: str = "domain",
    confidence: str = "high",
) -> Any:
    from merchant_risk.darkcrawl import LeakListing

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
    from merchant_risk.leakview import listing_names_merchant

    assert listing_names_merchant(_listing(site), Target.parse("shopwave.example", ["ShopWave"]))


def test_a_subdomain_merchant_matches_its_registrable_domain() -> None:
    from merchant_risk.leakview import listing_names_merchant

    assert listing_names_merchant(
        _listing("shopwave.example"), Target.parse("pay.shopwave.example")
    )


def test_a_domain_match_for_the_merchants_own_query_is_kept() -> None:
    from merchant_risk.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="SW Retail Group")
    assert listing_names_merchant(listing, target, "shopwave.example")
    assert not listing_names_merchant(listing, target, "shopwave")
    assert not listing_names_merchant(
        _listing(None, victim="SW Retail", confidence="medium"), target, "shopwave.example"
    )


def test_another_website_is_still_another_company() -> None:
    from merchant_risk.leakview import listing_names_merchant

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
    from merchant_risk.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="Other Corp")
    for query in ("evil.example@shopwave.example", "https://shopwave.example.evil.example/"):
        assert not listing_names_merchant(listing, target, query)


def test_telegram_sources_show_a_channel_id_unless_it_names_the_merchant() -> None:
    from merchant_risk.signals import telegram_ref

    target = Target.parse("shopwave.example", ["ShopWave"])
    assert (
        telegram_ref("demo-cards-channel", "7", 4180, target)
        == "Telegram channel id 7, message 4180"
    )
    assert telegram_ref("shopwave_deals", "9", 5, target) == "Telegram @shopwave_deals, message 5"


def test_a_victim_with_userinfo_is_not_the_merchant() -> None:
    from merchant_risk.leakview import listing_names_merchant

    target = Target.parse("shopwave.example", ["ShopWave"])
    listing = _listing(None, victim="evil.example@shopwave.example", how="exact")
    assert not listing_names_merchant(listing, target, "shopwave")


def test_leak_listings_record_how_they_were_matched() -> None:
    from merchant_risk.leakview import listing_basis

    target = Target.parse("shopwave.example", ["ShopWave"])
    assert listing_basis(_listing("shopwave.example"), target) == "website"
    assert listing_basis(_listing(None, victim="X"), target, "shopwave.example") == "domain"
    assert listing_basis(_listing(None, victim="ShopWave Ltd", how="exact"), target) == "name"
    assert listing_basis(_listing("other.example"), target) is None

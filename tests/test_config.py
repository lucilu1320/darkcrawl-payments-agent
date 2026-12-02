"""The merchant: parsing, word-boundary matching, own hosts and lookalikes."""

import pytest

from payments_agent.config import ConfigError, Target, host_of


@pytest.mark.parametrize(
    ("raw", "host"),
    [
        ("https://shopwave.example/", "shopwave.example"),
        ("shopwave.example/", "shopwave.example"),
        ("SHOPWAVE.EXAMPLE", "shopwave.example"),
        ("http://www.shopwave.example:8443/checkout?x=1", "shopwave.example"),
        ("shop.shopwave.example", "shop.shopwave.example"),
        ("not a host", ""),
    ],
)
def test_host_of_normalises_websites(raw: str, host: str) -> None:
    assert host_of(raw) == host


def test_subdomains_and_the_registrable_domain_are_the_merchant() -> None:
    target = Target.parse("pay.shopwave.example")
    assert target.registrable == "shopwave.example"
    assert target.owns("shopwave.example") and target.owns("shop.shopwave.example")
    assert not target.owns("shopwave-pay.example")


def test_mentions_use_word_boundaries() -> None:
    target = Target.parse("shopwave.example", ["ShopWave"])
    assert target.mentions("cards from shopwave.example today")
    assert target.mentions("the SHOPWAVE checkout")
    assert target.mentions("clone at shopwave-pay.example")
    assert not target.mentions("myshopwaveclone and shopwaves")
    assert target.imitates("shopwave.example.evil.example")  # the name used as a lookalike


def test_a_short_label_needs_a_brand() -> None:
    with pytest.raises(ConfigError, match="--brand"):
        Target.parse("pay.in")
    target = Target.parse("pay.in", ["PayIn Wallet"])
    assert "pay" not in target.terms
    assert not target.mentions("pay with your card")
    assert target.mentions("payin wallet logins") and target.mentions("visit pay.in now")


def test_short_brands_are_refused() -> None:
    with pytest.raises(ConfigError):
        Target.parse("shopwave.example", ["SW"])


def test_lookalikes_need_the_label_as_its_own_token() -> None:
    shop = Target.parse("shop.example")
    assert shop.imitates("shop-pay.example") and shop.imitates("login.shop.example.co")
    assert not shop.imitates("bigshop.com") and not shop.imitates("shopping.example")
    assert not shop.imitates("shop.example")  # its own domain is not a lookalike


PLATFORMS = [
    "mystore.myshopify.com",
    "mystore.wixsite.com",
    "mystore.blogspot.com",
    "mystore.github.io",
]


@pytest.mark.parametrize("domain", PLATFORMS)
def test_a_store_on_a_shared_platform_is_only_that_store(domain: str) -> None:
    target = Target.parse(domain)
    platform = domain.split(".", 1)[1]
    assert target.registrable == domain and target.label == "mystore"
    assert platform.split(".")[0] not in target.terms
    assert not target.mentions(f"selling cards from {platform.split('.')[0]} stores")
    assert target.mentions("mystore cards for sale")
    other = f"othershop.{platform}"
    assert not target.owns(other) and not target.imitates(other)


def test_a_bare_platform_suffix_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"myshopify\.com is a public suffix, not a site"):
        Target.parse("myshopify.com")


def test_run_together_lookalikes_need_a_long_label() -> None:
    target = Target.parse("shopwave.example")
    assert target.imitates("shopwavepay.example") and target.imitates("myshopwave.example")
    short = Target.parse("shop.example")
    assert not short.imitates("bigshop.com") and not short.imitates("shopify.example")


def test_host_of_refuses_userinfo() -> None:
    assert host_of("evil.example@shopwave.example") == ""
    assert host_of("https://shopwave.example@evil.example/") == ""

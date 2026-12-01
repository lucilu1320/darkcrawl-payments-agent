"""The merchant: parsing, word-boundary matching, own hosts and lookalikes."""

import pytest

from merchant_risk.config import ConfigError, Target, host_of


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

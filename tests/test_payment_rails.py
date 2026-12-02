"""A payment brand named as a way to pay is not the merchant whose data is offered."""

import json

import pytest

from payments_agent.classify import classify
from payments_agent.config import Target
from payments_agent.models import Category, Confidence, RiskLevel, Signal
from payments_agent.risk import risk_level
from tests.fakes import FakeModel, message, text

PAYTM = Target.parse("paytm.com", ["Paytm"])


def _page(body: str) -> Signal:
    return Signal("S1", "search_result", "t", body, "onion search result", "")


def _says(category: str) -> FakeModel:
    answer = {
        "findings": [
            {
                "signal_id": "S1",
                "category": category,
                "confidence": "low",
                "description": "Paytm is mentioned.",
            }
        ]
    }
    return FakeModel(message("end_turn", text(json.dumps(answer))))


@pytest.mark.parametrize(
    "body",
    [
        "Fresh CC with CVV, valid 90%, we accept Paytm and BTC",
        "PayTM Transfer Archives - Buy CVV Dumps with PIN | Valid Fullz 2026 - cvvdump",
        "Paytm cashout service, fresh cvv",
        "Paytm cash-out and Paytm loading service, cvv for sale",
        "Paytm to bank method, fresh dumps, price per card",
        "Paytm carding method 2026, fullz for sale",
        "Paytm exchange service, cvv in stock",
        "Dumps and fullz for sale. Payment methods: BTC, Paytm, USDT",
        "Selling cvv, price in shop, deposit via Paytm",
        "fresh cards with cvv, pay with Paytm/UPI",
        "Escrow ok, cards for sale, BTC / Paytm / PayPal accepted",
    ],
)
def test_a_brand_named_as_a_payment_method_is_not_an_offer_of_its_data(body: str) -> None:
    for model in (_says("chatter"), None):
        [finding] = classify([_page(body)], PAYTM, model=model).findings
        assert finding.category is Category.CHATTER and not finding.review
        assert risk_level([finding]) is RiskLevel.LOW


@pytest.mark.parametrize(
    ("body", "category"),
    [
        ("Paytm customer database 3.4M rows for sale", Category.CUSTOMER_DATA_OFFERED),
        ("Paytm accounts with balance for sale", Category.CREDENTIAL_LEAK),
        ("Paytm transfer logs for sale", Category.CUSTOMER_DATA_OFFERED),
        ("Paytm exchange database for sale", Category.CUSTOMER_DATA_OFFERED),
        ("Paytm loads accounts dump, price in shop", Category.CREDENTIAL_LEAK),
        ("Paytm transfer customer data, escrow ok", Category.CUSTOMER_DATA_OFFERED),
        (
            "Paytm customer dump 2M rows for sale, we accept Paytm and BTC",
            Category.CUSTOMER_DATA_OFFERED,
        ),
        (
            "cards from Paytm checkout with cvv, price per card, pay with BTC",
            Category.CARD_DATA_OFFERED,
        ),
    ],
)
def test_the_floor_still_holds_when_the_brand_is_the_source(body: str, category: Category) -> None:
    [finding] = classify([_page(body)], PAYTM, model=_says("chatter")).findings
    assert finding.category is category
    assert finding.confidence is Confidence.LOW and finding.review


def test_an_empty_leak_site_context_section_is_hidden() -> None:
    from dataclasses import replace

    from payments_agent.config import Settings
    from payments_agent.demo import demo_client, demo_plan
    from payments_agent.pipeline import run_check
    from payments_agent.report import render_markdown
    from payments_agent.report_html import render_html

    target = Target.parse("shopwave.example", ["ShopWave"])
    report = run_check(target, Settings(), demo_client(), demo_plan(), sleep=lambda _: None)
    assert "Leak-site context" in render_markdown(report)
    empty = replace(report, context=())
    assert "Leak-site context" not in render_markdown(empty)
    assert "Leak-site context" not in render_html(empty)


@pytest.mark.parametrize(
    "body",
    ["Paytm loads, cvv for sale", "Paytm exchange, cvv in stock", "Paytm method, fullz for sale"],
)
def test_bare_generic_service_words_are_not_payment_rails(body: str) -> None:
    [finding] = classify([_page(body)], PAYTM, model=_says("chatter")).findings
    assert finding.category is Category.CARD_DATA_OFFERED and finding.review

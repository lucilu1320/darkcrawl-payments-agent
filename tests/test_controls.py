"""The deterministic mapping from findings to catalogue controls."""

import pytest

from payments_agent.controls import CatalogueError, load_catalogue, parse_catalogue, plan_actions
from payments_agent.models import Category, Confidence, Finding


def _finding(fid: str, category: Category, confidence: Confidence = Confidence.HIGH) -> Finding:
    return Finding(
        id=fid,
        signal_id=f"S{fid[1:]}",
        category=category,
        description="d",
        confidence=confidence,
        source_ref="ref",
        date="2026-11-20",
        date_kind="fetched",
    )


def test_catalogue_loads_with_a_version() -> None:
    catalogue = load_catalogue()
    assert catalogue.version
    assert len(catalogue.controls) >= 10


@pytest.mark.parametrize("category", [c for c in Category if c is not Category.NOISE])
def test_every_class_but_noise_maps_to_existing_controls(category: Category) -> None:
    catalogue = load_catalogue()
    ids = catalogue.by_class[category]
    assert ids, category
    assert all(cid in catalogue.controls for cid in ids)


def test_noise_maps_to_nothing() -> None:
    assert load_catalogue().by_class[Category.NOISE] == ()


def test_expected_payment_controls_per_class() -> None:
    by_class = load_catalogue().by_class
    assert "PAY-3DS-STEPUP" in by_class[Category.CARD_DATA_OFFERED]
    assert "PAY-VELOCITY" in by_class[Category.CARD_DATA_OFFERED]
    assert "ACC-ROTATE-KEYS" in by_class[Category.CREDENTIAL_LEAK]
    assert "ACC-ENFORCE-2FA" in by_class[Category.CREDENTIAL_LEAK]
    assert "CUS-ATO-WATCH" in by_class[Category.CUSTOMER_DATA_OFFERED]
    assert "RAN-CONTACT-MERCHANT" in by_class[Category.RANSOMWARE_LISTING]
    assert "BRD-TAKEDOWN" in by_class[Category.BRAND_IMPERSONATION]


def test_actions_cite_their_findings_and_dedupe_shared_controls() -> None:
    findings = [
        _finding("F1", Category.CREDENTIAL_LEAK),
        _finding("F2", Category.RANSOMWARE_LISTING),
        _finding("F3", Category.CREDENTIAL_LEAK),
    ]
    actions = plan_actions(findings, load_catalogue())
    rotate = [a for a in actions if a.control.id == "ACC-ROTATE-KEYS"]
    assert len(rotate) == 1
    assert rotate[0].finding_ids == ("F1", "F2", "F3")
    assert all(a.finding_ids for a in actions)


def test_actions_are_ordered_urgency_then_impact_then_effort() -> None:
    findings = [_finding(f"F{i}", c) for i, c in enumerate(Category, start=1)]
    actions = plan_actions(findings, load_catalogue())
    urgency = {"now": 0, "this_week": 1, "watch": 2}
    impact = {"high": 0, "med": 1, "low": 2}
    effort = {"low": 0, "med": 1, "high": 2}
    keys = [
        (urgency[a.control.urgency], impact[a.control.impact], effort[a.control.effort])
        for a in actions
    ]
    assert keys == sorted(keys)
    assert actions[0].control.urgency == "now"


def test_noise_only_gives_no_actions() -> None:
    assert plan_actions([_finding("F1", Category.NOISE)], load_catalogue()) == []


def test_mapping_is_deterministic() -> None:
    findings = [_finding("F1", Category.CARD_DATA_OFFERED), _finding("F2", Category.CHATTER)]
    first = plan_actions(findings, load_catalogue())
    assert first == plan_actions(list(reversed(findings)), load_catalogue())


def test_a_class_naming_an_unknown_control_is_refused() -> None:
    raw = {
        "version": "x",
        "classes": {c.value: {"controls": ["NOPE"]} for c in Category},
        "controls": [],
    }
    with pytest.raises(CatalogueError):
        parse_catalogue(raw)


def test_a_missing_class_is_refused() -> None:
    raw = {"version": "x", "classes": {}, "controls": []}
    with pytest.raises(CatalogueError):
        parse_catalogue(raw)


def test_a_bad_urgency_is_refused() -> None:
    control = {
        "id": "A",
        "title": "t",
        "why": "w",
        "effort": "low",
        "urgency": "someday",
        "impact": "low",
    }
    raw = {
        "version": "x",
        "classes": {c.value: {"controls": []} for c in Category},
        "controls": [control],
    }
    with pytest.raises(CatalogueError):
        parse_catalogue(raw)


def test_actions_backed_only_by_review_findings_are_verify_first_this_week() -> None:
    from dataclasses import replace

    review = replace(_finding("F1", Category.CARD_DATA_OFFERED), review=True)
    actions = plan_actions([review], load_catalogue())
    assert actions and all(a.verify_first for a in actions)
    assert all(a.urgency in ("this_week", "watch") for a in actions)
    mixed = plan_actions([review, _finding("F2", Category.CARD_DATA_OFFERED)], load_catalogue())
    assert not any(a.verify_first for a in mixed)
    assert any(a.urgency == "now" for a in mixed)

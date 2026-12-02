"""The control catalogue and the deterministic mapping from findings to actions.

The model never chooses a control. It classifies; this code looks the class up in
`controls.yaml` and orders the result: urgency first, then impact, then effort.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from payments_agent.models import Action, Category, Control, Finding

URGENCY_RANK = {"now": 0, "this_week": 1, "watch": 2}
IMPACT_RANK = {"high": 0, "med": 1, "low": 2}
EFFORT_RANK = {"low": 0, "med": 1, "high": 2}


class CatalogueError(ValueError):
    """The catalogue file is malformed or inconsistent."""


class _ControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Z]{2,4}-[A-Z0-9-]{2,30}$")
    title: str = Field(min_length=3, max_length=120)
    why: str = Field(min_length=3, max_length=400)
    effort: Literal["low", "med", "high"]
    urgency: Literal["now", "this_week", "watch"]
    impact: Literal["low", "med", "high"]


class _ClassIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    controls: list[str]


class _CatalogueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1)
    classes: dict[str, _ClassIn]
    controls: list[_ControlIn]


@dataclass(frozen=True)
class Catalogue:
    version: str
    controls: Mapping[str, Control]
    by_class: Mapping[Category, tuple[str, ...]]


def parse_catalogue(raw: Any) -> Catalogue:
    """Validate the catalogue: every class present, every referenced control defined."""
    try:
        parsed = _CatalogueIn.model_validate(raw)
    except ValidationError as exc:
        raise CatalogueError(
            f"controls catalogue is invalid: {exc.error_count()} error(s)"
        ) from exc
    controls = {c.id: Control(**c.model_dump()) for c in parsed.controls}
    if len(controls) != len(parsed.controls):
        raise CatalogueError("controls catalogue has a duplicate control id")
    missing = [c.value for c in Category if c.value not in parsed.classes]
    unknown = [name for name in parsed.classes if name not in {c.value for c in Category}]
    if missing or unknown:
        raise CatalogueError(f"catalogue classes do not match the taxonomy: {missing or unknown}")
    by_class: dict[Category, tuple[str, ...]] = {}
    for category in Category:
        ids = tuple(parsed.classes[category.value].controls)
        undefined = [cid for cid in ids if cid not in controls]
        if undefined:
            raise CatalogueError(f"class {category.value} names undefined controls {undefined}")
        by_class[category] = ids
    return Catalogue(version=parsed.version, controls=controls, by_class=by_class)


def load_catalogue() -> Catalogue:
    text = files("payments_agent").joinpath("controls.yaml").read_text(encoding="utf-8")
    return parse_catalogue(yaml.safe_load(text))


def _priority(action: Action) -> tuple[int, int, int, int, str]:
    """Urgency, then impact, then effort; among equals, the action backed by more findings."""
    c = action.control
    return (
        URGENCY_RANK[action.urgency or c.urgency],
        IMPACT_RANK[c.impact],
        EFFORT_RANK[c.effort],
        -len(action.finding_ids),
        c.id,
    )


def plan_actions(findings: Iterable[Finding], catalogue: Catalogue) -> list[Action]:
    """One action per control the findings call for, citing every finding behind it. An action
    backed only by findings that need human review is marked "verify first", and its urgency
    is capped at this week."""
    cited: dict[str, list[Finding]] = {}
    for finding in sorted(findings, key=lambda f: int(f.id[1:])):
        for control_id in catalogue.by_class[finding.category]:
            cited[control_id] = [*cited.get(control_id, []), finding]
    actions = []
    for control_id, behind in cited.items():
        control = catalogue.controls[control_id]
        verify = all(f.review for f in behind)
        urgency = "this_week" if verify and control.urgency == "now" else control.urgency
        actions.append(
            Action(
                control=control,
                finding_ids=tuple(f.id for f in behind),
                urgency=urgency,
                verify_first=verify,
            )
        )
    return sorted(actions, key=_priority)

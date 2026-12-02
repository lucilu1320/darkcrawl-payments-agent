"""Offline demo: synthetic DarkCrawl data for `shopwave.example`, a scripted research plan and
recorded model answers.

The scripted plan stands in for Claude in the research loop, and `ReplayModel` stands in for
Claude in classification and the summary, answering from `demo_data/demo_model.json`. Both use
the same `create()` interface as the live model, so the demo goes through the real loop, tools,
guards, classification checks, rules floor, control mapping, risk rule and renderers. It needs no
keys, gives the same report every time, and the report says plainly that it is a demo.
"""

import json
import re
from importlib.resources import files
from typing import Any

from anthropic.types.beta import BetaMessage, BetaTextBlock, BetaToolUseBlock, BetaUsage

from payments_agent.darkcrawl import DarkCrawlClient
from payments_agent.fixtures import DEMO_BASE_URL, DEMO_DOMAIN, DEMO_KEY, fixture_transport
from payments_agent.pipeline import Plan

DEMO_BRANDS = ("ShopWave",)
DEMO_TIME = "2026-12-01 09:00 UTC"
DEMO_MODE = "demo: synthetic data, recorded model answers, no live calls"
_SIGNAL_ID_RE = re.compile(r'<untrusted_data id="(S\d+)"')


def _message(text: str, model: str) -> BetaMessage:
    return BetaMessage(
        id=f"msg_{model}",
        content=[BetaTextBlock(type="text", text=text)],
        model=model,
        role="assistant",
        stop_reason="end_turn",
        type="message",
        usage=BetaUsage(input_tokens=0, output_tokens=0),
    )


class ReplayModel:
    """Recorded, synthetic answers in place of Claude for classification and the summary.

    A classification request (one with a JSON schema) gets the recorded answer for each signal
    id in the prompt, as the JSON the schema asks for; any other request gets the recorded
    summary. Everything it returns is then checked by the same code as a live answer."""

    def __init__(self) -> None:
        path = files("payments_agent").joinpath("demo_data", "demo_model.json")
        recorded = json.loads(path.read_text(encoding="utf-8"))
        self.answers: dict[str, dict[str, str]] = recorded["classification"]
        self.summary: str = recorded["summary"]
        self.requests: list[dict[str, Any]] = []

    def answers_json(self, signal_ids: list[str] | None = None) -> str:
        ids = signal_ids if signal_ids is not None else list(self.answers)
        findings = [{"signal_id": i, **self.answers[i]} for i in ids if i in self.answers]
        return json.dumps({"findings": findings})

    def create(self, **params: Any) -> BetaMessage:
        self.requests.append(params)
        if "format" in (params.get("output_config") or {}):
            prompt = str(params["messages"][0]["content"])
            return _message(self.answers_json(_SIGNAL_ID_RE.findall(prompt)), "recorded-demo")
        return _message(self.summary, "recorded-demo")


class ScriptedModel:
    """Replays `demo_data/research_plan.json`, one assistant turn per call."""

    def __init__(self) -> None:
        path = files("payments_agent").joinpath("demo_data", "research_plan.json")
        self.turns: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["turns"]
        self.calls = 0

    def create(self, **_params: Any) -> BetaMessage:
        turn = self.turns[min(self.calls, len(self.turns) - 1)]
        self.calls += 1
        blocks: list[BetaTextBlock | BetaToolUseBlock] = [
            BetaTextBlock(type="text", text=turn["text"])
        ]
        blocks += [
            BetaToolUseBlock(
                type="tool_use",
                id=f"toolu_demo_{self.calls:02d}_{i}",
                name=t["name"],
                input=t["input"],
            )
            for i, t in enumerate(turn["tools"])
        ]
        return BetaMessage(
            id=f"msg_demo_{self.calls:02d}",
            content=list(blocks),
            model="scripted-demo",
            role="assistant",
            stop_reason="tool_use" if turn["tools"] else "end_turn",
            type="message",
            usage=BetaUsage(input_tokens=0, output_tokens=0),
        )


def demo_client() -> DarkCrawlClient:
    return DarkCrawlClient(DEMO_BASE_URL, DEMO_KEY, transport=fixture_transport())


def demo_plan() -> Plan:
    """The one demo set-up, used by the CLI and the tests alike."""
    return Plan(
        mode=DEMO_MODE,
        researcher=ScriptedModel(),
        research_label="scripted research plan standing in for Claude (demo)",
        analyst=ReplayModel(),
        analyst_label="recorded model answers (demo)",
        generated_at=DEMO_TIME,
    )


__all__ = [
    "DEMO_BRANDS",
    "DEMO_DOMAIN",
    "DEMO_MODE",
    "DEMO_TIME",
    "ReplayModel",
    "ScriptedModel",
    "demo_client",
    "demo_plan",
]

"""Offline demo: synthetic DarkCrawl data for `shopwave.example` and a scripted research plan.

The scripted plan stands in for Claude in the research loop only, so the demo needs no keys and
gives the same report every time. It goes through the real loop, tools, guards, classifier
fallback, control mapping and renderers; the report says plainly that it is a demo.
"""

import json
from importlib.resources import files
from typing import Any

from anthropic.types.beta import BetaMessage, BetaTextBlock, BetaToolUseBlock, BetaUsage

from merchant_risk.darkcrawl import DarkCrawlClient
from merchant_risk.fixtures import DEMO_BASE_URL, DEMO_DOMAIN, DEMO_KEY, fixture_transport

DEMO_BRANDS = ("ShopWave",)
DEMO_TIME = "2026-12-01 09:00 UTC"


class ScriptedModel:
    """Replays `demo_data/research_plan.json`, one assistant turn per call."""

    def __init__(self) -> None:
        path = files("merchant_risk").joinpath("demo_data", "research_plan.json")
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


__all__ = ["DEMO_BRANDS", "DEMO_DOMAIN", "DEMO_TIME", "ScriptedModel", "demo_client"]

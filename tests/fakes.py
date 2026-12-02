"""A fake Claude for tests: replays scripted replies and records every request."""

import itertools
from typing import Any

from anthropic.types.beta import BetaMessage, BetaTextBlock, BetaToolUseBlock, BetaUsage

from payments_agent.llm import ModelError

_ids = itertools.count(1)


def text(value: str) -> BetaTextBlock:
    return BetaTextBlock(type="text", text=value)


def tool(name: str, **inputs: Any) -> BetaToolUseBlock:
    return BetaToolUseBlock(type="tool_use", id=f"toolu_{next(_ids):04d}", name=name, input=inputs)


def message(stop_reason: str, *blocks: BetaTextBlock | BetaToolUseBlock) -> BetaMessage:
    return BetaMessage(
        id=f"msg_{next(_ids):04d}",
        content=list(blocks),
        model="claude-sonnet-5-5",
        role="assistant",
        stop_reason=stop_reason,  # type: ignore[arg-type]
        type="message",
        usage=BetaUsage(input_tokens=0, output_tokens=0),
    )


class FakeModel:
    """Returns the scripted replies in order; once they run out, repeats the last one."""

    def __init__(self, *replies: BetaMessage | ModelError) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    def create(self, **params: Any) -> BetaMessage:
        self.requests.append({**params, "messages": list(params.get("messages", []))})
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if isinstance(reply, ModelError):
            raise reply
        return reply

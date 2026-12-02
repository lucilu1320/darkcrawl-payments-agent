"""The baseline research pass: calls the code makes itself, before the model loop.

Coverage must not depend on the model remembering to search the brand as well as the domain.
So the code always runs the leak-site check for the domain (and its registrable domain when
that differs), and the stored-page and Telegram searches for the domain, every brand and the
bare name (when it has at least five letters). The model then follows up within the same caps.
"""

import json
from dataclasses import dataclass
from typing import Any

from payments_agent.config import RUN_TOGETHER_MIN, Target
from payments_agent.tools import ToolExecutor, ToolOutcome

Call = tuple[str, dict[str, Any]]


def describe_call(name: str, raw: dict[str, Any]) -> str:
    """`search_stored_pages(query="shopwave", source="pages")` for the run log, values cut."""
    args = ", ".join(f"{k}={json.dumps(str(v)[:60])}" for k, v in sorted(raw.items()))
    return f"{name}({args})"


def baseline_calls(target: Target) -> list[Call]:
    leak = [target.domain, target.registrable]
    label = [target.label] if len(target.label) >= RUN_TOGETHER_MIN else []
    terms = list(dict.fromkeys([target.domain, *(b.lower() for b in target.brands), *label]))
    calls: list[Call] = [
        ("check_leak_sites", {"query": q, "min_confidence": "medium"}) for q in dict.fromkeys(leak)
    ]
    for source in ("pages", "telegram"):
        calls += [("search_stored_pages", {"query": t, "source": source}) for t in terms]
    return calls


@dataclass(frozen=True)
class BaselineResult:
    """One baseline call and what came back, as the model will see it: a tool result."""

    tool_use_id: str
    name: str
    raw: dict[str, Any]
    outcome: ToolOutcome


def run_baseline(executor: ToolExecutor, calls: list[Call]) -> tuple[BaselineResult, ...]:
    """Run the calls in order, before the model. A refused key raises and stops the run."""
    return tuple(
        BaselineResult(f"toolu_baseline_{i:02d}", name, raw, executor.run(name, raw))
        for i, (name, raw) in enumerate(calls, start=1)
    )


def baseline_turns(results: tuple[BaselineResult, ...]) -> list[dict[str, Any]]:
    """The baseline as the model sees it: an assistant turn with one tool_use per call, then a
    user turn with the matching tool_results, framed exactly like the model's own calls. So
    dark-web text never sits inside the operator's message."""
    if not results:
        return []
    uses = [
        {"type": "tool_use", "id": r.tool_use_id, "name": r.name, "input": r.raw} for r in results
    ]
    outcomes = [
        {
            "type": "tool_result",
            "tool_use_id": r.tool_use_id,
            "content": r.outcome.text,
            "is_error": r.outcome.is_error,
        }
        for r in results
    ]
    return [{"role": "assistant", "content": uses}, {"role": "user", "content": outcomes}]

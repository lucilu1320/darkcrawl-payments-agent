"""The baseline research pass: calls the code makes itself, before the model loop.

Coverage must not depend on the model remembering to search the brand as well as the domain.
So the code always runs the leak-site check for the domain (and its registrable domain when
that differs), and the stored-page and Telegram searches for the domain, every brand and the
bare name (when it has at least five letters). The model then follows up within the same caps.
"""

import json
from typing import Any

from payments_agent.config import RUN_TOGETHER_MIN, Target
from payments_agent.tools import ToolExecutor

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


def run_baseline(executor: ToolExecutor, calls: list[Call]) -> tuple[tuple[str, ...], str]:
    """Run the calls in order. Returns the run log and the results, as the model will see them
    in its opening message (untrusted text stays framed exactly as in a tool result)."""
    log: list[str] = []
    results: list[str] = []
    for name, raw in calls:
        outcome = executor.run(name, raw)
        log.append(describe_call(name, raw))
        status = "failed" if outcome.is_error else "done"
        results.append(f"[{describe_call(name, raw)}: {status}]\n{outcome.text}")
    return tuple(log), "\n\n".join(results)

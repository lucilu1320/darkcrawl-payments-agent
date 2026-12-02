"""One follow-up question to Kipp, DarkCrawl's read-only research agent.

Polling is bounded by min(KIPP_POLL_SECONDS, the run's time left); a job still running when
that runs out is cancelled (`DELETE /v2/agent/{id}`), so it spends nothing more. The answer
becomes one signal, cut and masked like any other untrusted text.
"""

from collections.abc import Callable

from payments_agent.config import ANSWER_CHARS, KIPP_POLL_INTERVAL_S, KIPP_POLL_SECONDS
from payments_agent.darkcrawl import DarkCrawlClient, DarkCrawlError
from payments_agent.models import Signal
from payments_agent.signals import SignalStore, onion_host, safe_id


def _cancel(client: DarkCrawlClient, job_id: str) -> None:
    """Best effort: a job that cannot be cancelled still stops at DarkCrawl's own limits."""
    try:
        client.cancel_agent(job_id)
    except DarkCrawlError:
        return


def ask_kipp(
    client: DarkCrawlClient,
    store: SignalStore,
    question: str,
    *,
    deadline: float,
    sleep: Callable[[float], None],
    monotonic: Callable[[], float],
) -> tuple[str, bool, tuple[Signal | None, bool] | None]:
    """The tool result header, whether it is an error, and the stored answer (if any)."""
    job = client.start_agent(question)
    give_up = min(monotonic() + KIPP_POLL_SECONDS, deadline)
    status = client.agent_status(job.id)
    while status.status == "processing" and monotonic() + KIPP_POLL_INTERVAL_S < give_up:
        sleep(KIPP_POLL_INTERVAL_S)
        status = client.agent_status(job.id)
    if status.status != "completed":
        if status.status == "processing":
            _cancel(client, job.id)
            return "ask_kipp: Kipp did not finish in time; it was cancelled.", True, None
        return "ask_kipp: Kipp failed; continue without it.", True, None
    answer = str((status.data or {}).get("answer", ""))
    first = next((s for s in status.sources if safe_id(s.scrape_id)), None)
    cited = safe_id(first.scrape_id) if first else None
    added = store.add(
        key=f"kipp:{job.id}",
        kind="kipp_answer",
        title="Kipp follow-up answer",
        text=answer,
        source_ref=f"Kipp job {job.id}" + (f", citing capture {cited}" if cited else ""),
        date=first.fetched_at or "" if first else "",
        refs=tuple(
            r
            for src in status.sources
            for r in (f"capture {safe_id(src.scrape_id) or ''}", onion_host(src.url))
            if r and r != "capture "
        ),
        text_limit=ANSWER_CHARS,
    )
    return f"ask_kipp: answered, citing {len(status.sources)} source(s).", False, added

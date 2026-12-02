"""`report.html`: one self-contained page (inline CSS, no scripts, no external assets).

Every value is HTML-escaped. Sources are shown as text, not links, so nobody opens a dark-web
address by accident from a report.
"""

from html import escape

from payments_agent.branding import APP_TITLE, DATA_CREDIT
from payments_agent.leakview import LEAK_GUIDANCE
from payments_agent.models import CATEGORY_LABELS, Finding
from payments_agent.report import (
    SAFETY_LINES,
    Report,
    cited_text,
    confidence_text,
    coverage_text,
    date_text,
    risk_label,
    when_text,
)

_CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--muted:#5f5f5a;--line:#e3e2dc;--code:#f0efe9;
--high:#b42318;--elevated:#b54708;--low:#475467;--none:#067647;--now:#b42318;--week:#b54708;
--watch:#475467;--unknown:#6941c6}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--card:#1d1d1b;--ink:#ecebe6;
--muted:#a3a29b;--line:#34332f;--code:#2a2926;--high:#f97066;--elevated:#fdb022;--low:#98a2b3;
--none:#47cd89;--now:#f97066;--week:#fdb022;--watch:#98a2b3;--unknown:#b692f6}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:1040px;margin:0 auto;padding:32px 16px 48px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 12px}
.meta,.muted{color:var(--muted);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:20px}
.risk{display:flex;gap:20px;align-items:flex-start;margin-top:20px}
.badge{flex:none;border-radius:8px;padding:10px 14px;color:#fff;font-weight:700;
letter-spacing:.06em;text-transform:uppercase;font-size:14px}
.b-high{background:var(--high)}.b-elevated{background:var(--elevated)}
.b-low{background:var(--low)}.b-none{background:var(--none)}
.b-unknown{background:var(--unknown)}
.partial{margin:16px 0 0;padding:10px 14px;border-radius:8px;border:1px solid var(--elevated);
font-weight:600}
.reason{font-weight:600;margin:0 0 6px}.summary{margin:0}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);
border-radius:10px;overflow:hidden;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--line)}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
tr:last-child td{border-bottom:0}
.when{font-weight:700;white-space:nowrap}.w-now{color:var(--now)}.w-this_week{color:var(--week)}
.w-watch{color:var(--watch)}
.why{color:var(--muted);font-size:13px;margin-top:4px}
code{background:var(--code);border-radius:4px;padding:1px 5px;font-size:12px;overflow-wrap:anywhere}
.id{font-weight:700;white-space:nowrap}
ul{padding-left:20px}li{margin:4px 0}
blockquote{margin:12px 0;padding:8px 14px;border-left:3px solid var(--line);color:var(--muted)}
details summary{cursor:pointer;color:var(--muted);margin:8px 0}
footer{margin-top:36px;color:var(--muted);font-size:13px}
.scroll{overflow-x:auto}
"""


def _e(text: str) -> str:
    return escape(text, quote=True)


def _actions(report: Report) -> str:
    if not report.actions:
        return '<p class="muted">No payment control is called for by these findings.</p>'
    rows = []
    for i, a in enumerate(report.actions, start=1):
        c = a.control
        rows.append(
            f"<tr><td>{i}</td><td class='when w-{_e(a.urgency or c.urgency)}'>"
            f"{_e(when_text(a))}</td>"
            f"<td><strong>{_e(c.title)}</strong> <code>{_e(c.id)}</code>"
            f"<div class='why'>{_e(c.why)}</div></td><td>{_e(c.effort)}</td>"
            f"<td>{_e(c.impact)}</td><td>{_e(cited_text(a))}</td></tr>"
        )
    head = (
        "<tr><th>#</th><th>When</th><th>Action</th><th>Effort</th><th>Impact</th>"
        "<th>Because of</th></tr>"
    )
    return f"<div class='scroll'><table>{head}{''.join(rows)}</table></div>"


def _findings(findings: tuple[Finding, ...]) -> str:
    head = (
        "<tr><th>ID</th><th>Class</th><th>Confidence</th><th>Date</th>"
        "<th>What was found</th><th>Source</th></tr>"
    )
    rows = "".join(
        f"<tr><td class='id'>{_e(f.id)}</td><td>{_e(CATEGORY_LABELS[f.category])}</td>"
        f"<td>{_e(confidence_text(f))}</td><td>{_e(date_text(f))}</td>"
        f"<td>{_e(f.description)}</td><td><code>{_e(f.source_ref)}</code></td></tr>"
        for f in findings
    )
    return f"<div class='scroll'><table>{head}{rows}</table></div>"


def _how(report: Report) -> str:
    base = "".join(f"<li><code>{_e(c)}</code></li>" for c in report.baseline_calls)
    calls = "".join(f"<li><code>{_e(c)}</code></li>" for c in report.tool_calls)
    items = [
        f"Baseline (run by code before the model): {len(report.baseline_calls)} call(s)."
        f"<ul>{base}</ul>",
        f"Research: {_e(report.research)}; {len(report.tool_calls)} further tool call(s); "
        f"stopped: {_e(report.stop_reason)}.<ul>{calls}</ul>",
        f"Classification: {_e(report.classification)}.",
        f"Summary: {_e(report.summary_method)}.",
        *(_e(n) for n in report.notes),
        *(_e(line) for line in SAFETY_LINES),
    ]
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def render_html(report: Report) -> str:
    level = report.risk_level.value
    noise = (
        f"<details><summary>Set aside as noise ({len(report.noise)})</summary>"
        f"{_findings(report.noise)}</details>"
        if report.noise
        else ""
    )
    relevant = (
        _findings(report.relevant) if report.relevant else "<p class='muted'>Nothing relevant.</p>"
    )
    items = "".join(f"<li>{_e(x)}</li>" for x in report.context)
    context = (
        f"<h2>Leak-site context</h2>\n<ul>{items}</ul>\n"
        f"<blockquote>{_e(LEAK_GUIDANCE)}</blockquote>"
        if report.context
        else ""
    )
    title = f"{APP_TITLE}: {report.merchant_name}"
    partial = f"<p class='partial'>{_e(coverage_text(report))}</p>" if report.checks_failed else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{_e(title)}</title><style>{_CSS}</style></head>
<body><main>
<h1>{_e(report.merchant_name)} <span class="muted">({_e(report.merchant_domain)})</span></h1>
<div class="meta">{_e(APP_TITLE)} · Generated {_e(report.generated_at)} · Mode: {_e(report.mode)}
 · Control catalogue {_e(report.catalogue_version)}</div>
{partial}
<section class="card risk"><div class="badge b-{_e(level)}">{_e(risk_label(report))}</div>
<div><p class="reason">{_e(report.risk_reason)}</p><p class="summary">{_e(report.summary)}</p>
</div></section>
<h2>Prioritised actions</h2>
<p class="muted">Ordered by urgency, then impact, then effort. Each cites the findings behind it.
</p>
{_actions(report)}
<h2>Findings</h2>
{relevant}
{noise}
{context}
<h2>How this report was made</h2>
{_how(report)}
<footer>{_e(DATA_CREDIT)}. Sources are DarkCrawl capture ids, onion hosts and
Telegram message ids, shown as text, never as links.</footer>
</main></body></html>
"""

"""The report in the terminal, with rich. Text is printed as plain text (markup off), so nothing
from a dark-web page can style or rewrite the screen."""

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from payments_agent.models import CATEGORY_LABELS, Finding
from payments_agent.report import (
    Report,
    cited_text,
    confidence_text,
    coverage_text,
    date_text,
    risk_label,
    when_text,
)

LEVEL_STYLES = {
    "high": "bold white on red",
    "elevated": "bold black on dark_orange",
    "low": "bold white on grey42",
    "none": "bold white on green",
    "unknown": "bold white on purple",
}
URGENCY_STYLES = {"now": "bold red", "this_week": "bold dark_orange", "watch": "grey62"}


def _findings_table(title: str, findings: tuple[Finding, ...]) -> Table:
    table = Table(title=title, title_justify="left", expand=True, show_lines=False)
    table.add_column("ID", no_wrap=True)
    table.add_column("Class", ratio=1)
    table.add_column("Conf.", no_wrap=True)
    table.add_column("Date", no_wrap=True)
    table.add_column("What was found", ratio=3)
    for f in findings:
        table.add_row(
            Text(f.id),
            Text(CATEGORY_LABELS[f.category]),
            Text(confidence_text(f)),
            Text(date_text(f)),
            Text(f.description),
        )
    return table


def _actions_table(report: Report) -> Table:
    table = Table(title="Prioritised actions", title_justify="left", expand=True)
    table.add_column("#", no_wrap=True)
    table.add_column("When", no_wrap=True)
    table.add_column("Action", ratio=4)
    table.add_column("Effort", no_wrap=True)
    table.add_column("Impact", no_wrap=True)
    table.add_column("Because of", no_wrap=True)
    for i, a in enumerate(report.actions, start=1):
        c = a.control
        table.add_row(
            str(i),
            Text(when_text(a), style=URGENCY_STYLES[a.urgency or c.urgency]),
            Text(c.title),
            c.effort,
            c.impact,
            cited_text(a),
        )
    return table


def print_report(report: Report, console: Console | None = None) -> None:
    out = console or Console()
    level = report.risk_level.value
    head = Text.assemble(
        (f" {risk_label(report)} ", LEVEL_STYLES[level]), "  ", (report.risk_reason, "bold")
    )
    if report.checks_failed:
        out.print(Text(coverage_text(report), style="bold dark_orange"))
    title = f"{report.merchant_name} ({report.merchant_domain})"
    out.print(
        Panel(
            Group(head, Text(""), Text(report.summary)),
            title=title,
            subtitle=f"{report.mode} · {report.generated_at}",
        )
    )
    if report.actions:
        out.print(_actions_table(report))
    if report.relevant:
        out.print(_findings_table("Findings", report.relevant))
    if report.noise:
        out.print(_findings_table("Set aside as noise", report.noise))
    for line in report.context:
        out.print(Text(f"• {line}", style="grey62"))
    for note in report.notes:
        out.print(Text(f"Note: {note}", style="grey62"))

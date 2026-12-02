"""The command line: demo in one command, clear errors, keys never printed."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from payments_agent.cli import app
from payments_agent.privacy import find_violations
from payments_agent.report import PrivacyGateError, privacy_gate, visible_text

runner = CliRunner()


def test_demo_writes_both_reports(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "shopwave.example", "--demo", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    md = (tmp_path / "report.md").read_text()
    html = (tmp_path / "report.html").read_text()
    assert "Risk: HIGH RISK" in md and "HIGH RISK" in html
    assert find_violations(md) == [] and find_violations(visible_text(html)) == []
    assert "HIGH RISK" in result.output


def test_demo_refuses_a_real_domain(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "example.com", "--demo", "--out", str(tmp_path)])
    assert result.exit_code == 2
    assert not (tmp_path / "report.md").exists()


def test_live_mode_names_missing_keys_without_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DARKCRAWL_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-never-print")
    result = runner.invoke(app, ["check", "shopwave.example"])
    assert result.exit_code == 2
    assert "DARKCRAWL_API_KEY" in result.output
    assert "sk-ant-should-never-print" not in result.output


def test_a_bad_domain_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DARKCRAWL_API_KEY", "dc_x_y")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    result = runner.invoke(app, ["check", "not a domain"])
    assert result.exit_code == 2 and "plain host name" in result.output


def test_the_privacy_gate_withholds_raw_data() -> None:
    with pytest.raises(PrivacyGateError) as info:
        privacy_gate("contact bob@shopwave.example")
    assert "bob@" not in str(info.value)

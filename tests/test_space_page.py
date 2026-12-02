"""The hosted page's chrome: DarkCrawl's favicon and touch icon, no Gradio footer, the title."""

import importlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

SPACE = Path(__file__).resolve().parents[1] / "space"
sys.path.append(str(SPACE))

PNG = b"\x89PNG\r\n\x1a\n"


def _app(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    pytest.importorskip("gradio")
    for name in ("DARKCRAWL_API_KEY", "ANTHROPIC_API_KEY", "DEMO_PASSCODE", "SOURCE_URL"):
        monkeypatch.delenv(name, raising=False)
    import app

    return importlib.reload(app)


def test_the_launch_uses_darkcrawls_icons_and_no_gradio_footer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _app(monkeypatch)
    options = app.launch_options()
    assert options["footer_links"] == []
    favicon = Path(options["favicon_path"])
    assert favicon == SPACE / "favicon-32.png" and favicon.read_bytes().startswith(PNG)
    touch = SPACE / "apple-touch-icon.png"
    assert touch.read_bytes().startswith(PNG)
    assert options["allowed_paths"] == [str(touch)]  # exactly one file, no folders
    head = options["head"]
    assert head == f'<link rel="apple-touch-icon" href="/gradio_api/file={touch}">'
    assert options["theme"] is app.THEME and options["css"] == app.PAGE_CSS


def test_the_tab_title_is_the_product_name(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _app(monkeypatch).demo.title == "DarkCrawl AI Agent for Payments"


def test_our_own_footer_line_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch)
    values = [getattr(b, "value", None) for b in app.demo.blocks.values()]
    assert "Built on DarkCrawl's API (darkcrawl.dev)." in values

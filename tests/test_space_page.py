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
    font = SPACE / "newsreader-600-wordmark.woff2"
    assert font.read_bytes().startswith(b"wOF2")
    assert options["allowed_paths"] == [str(touch), str(font)]  # exact files, no folders
    head = options["head"]
    assert head == f'<link rel="apple-touch-icon" href="/gradio_api/file={touch}">'
    assert options["theme"] is app.THEME and options["css"] == app.PAGE_CSS
    assert options["ssr_mode"] is False and options["pwa"] is False
    (middleware,) = options["app_kwargs"]["middleware"]
    assert middleware.cls.__name__ == "ShareMetaMiddleware"
    tags = middleware.kwargs["tags"]
    assert 'og:title" content="DarkCrawl AI Agent for Payments"' in tags
    assert 'og:description" content="Give it a merchant&#x27;s domain."' in tags


def test_the_tab_title_follows_the_sites_pattern(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _app(monkeypatch).demo.title == "AI Agent for Payments · DarkCrawl"


def test_the_wordmark_matches_the_official_logo(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch)
    font = SPACE / "newsreader-600-wordmark.woff2"
    css = app.PAGE_CSS
    assert f"url('/gradio_api/file={font}') format('woff2')" in css
    assert "font-family: 'Newsreader'" in css and "font-weight: 600" in css
    assert "font-size: 27px" in css and "letter-spacing: -0.02em" in css
    assert "@media (max-width: 760px) { .dc-wordmark { font-size: 23px; } }" in css
    assert 'width="30" height="30"' in app.LOGO_HTML and "gap:10px" in app.LOGO_HTML
    assert 'class="dc-wordmark"' in app.LOGO_HTML


def test_our_own_footer_line_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch)
    values = [getattr(b, "value", None) for b in app.demo.blocks.values()]
    assert "Built on DarkCrawl's API (darkcrawl.dev)." in values

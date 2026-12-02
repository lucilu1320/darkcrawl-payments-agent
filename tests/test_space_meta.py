"""The hosted page's share tags: Gradio's own og/twitter tags replaced by DarkCrawl's."""

import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parents[1] / "space"))

import share_meta

GRADIO_HEAD = """<!doctype html><html><head>
<meta charset="utf-8" />
<meta property="og:title" content="Gradio" />
<meta property="og:url" content="{url}" />
<meta
    property="og:image"
    content="https://raw.githubusercontent.com/gradio-app/gradio/main/header-image.jpg"
/>
<meta name="twitter:creator" content="@Gradio" />
<meta name="twitter:title" content="Gradio" />
<title>x</title>
<meta property="og:url" content="https://gradio.app/" />
<meta name="twitter:creator" content="@teamGradio" />
</head><body>og:title stays in the body</body></html>"""

TAGS = share_meta.share_tags(
    title="DarkCrawl AI Agent for Payments",
    description="Give it a merchant's domain.",
    image="https://darkcrawl.dev/og/default.png",
)


def test_gradio_tags_are_replaced_by_ours_once() -> None:
    out = share_meta.rewrite_head(GRADIO_HEAD, TAGS)
    for gone in ("Gradio", "@teamGradio", "gradio.app", "header-image", "twitter:creator"):
        assert gone not in out.split("</head>")[0], gone
    assert out.count('<meta property="og:title" content="DarkCrawl AI Agent for Payments">') == 1
    assert '<meta property="og:site_name" content="DarkCrawl">' in out
    assert '<meta property="og:image" content="https://darkcrawl.dev/og/default.png">' in out
    assert '<meta name="twitter:card" content="summary_large_image">' in out
    assert "og:title stays in the body" in out
    assert out.index("og:site_name") > out.index('<meta charset="utf-8" />')


def test_values_are_escaped() -> None:
    tags = share_meta.share_tags(title='a "b" <c>', description="d", image="https://x/y.png")
    assert 'content="a &quot;b&quot; &lt;c&gt;"' in tags


async def _call(path: str, body: bytes, content_type: bytes) -> tuple[share_meta.Message, bytes]:
    async def downstream(scope: Any, receive: Any, send: Any) -> None:
        headers = [(b"content-type", content_type), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": body[:10], "more_body": True})
        await send({"type": "http.response.body", "body": body[10:], "more_body": False})

    sent: list[share_meta.Message] = []

    async def send(message: share_meta.Message) -> None:
        sent.append(message)

    async def receive() -> share_meta.Message:
        return {"type": "http.request"}

    middleware = share_meta.ShareMetaMiddleware(downstream, tags=TAGS)
    await middleware({"type": "http", "method": "GET", "path": path}, receive, send)
    start = sent[0]
    return start, b"".join(m.get("body", b"") for m in sent[1:])


def test_the_middleware_rewrites_the_page_and_fixes_its_length() -> None:
    start, body = asyncio.run(_call("/", GRADIO_HEAD.encode(), b"text/html; charset=utf-8"))
    text = body.decode()
    assert "@Gradio" not in text and "og:site_name" in text
    headers = dict(start["headers"])
    assert headers[b"content-length"] == str(len(body)).encode()


def test_the_middleware_leaves_other_responses_alone() -> None:
    for path, kind in (("/config", b"text/html"), ("/", b"application/json")):
        _, body = asyncio.run(_call(path, GRADIO_HEAD.encode(), kind))
        assert body == GRADIO_HEAD.encode()

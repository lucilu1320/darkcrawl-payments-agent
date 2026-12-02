"""DarkCrawl's share tags on the hosted page, in place of Gradio's.

Gradio's page template hard-codes its own Open Graph and Twitter tags (og:title "Gradio", the
Gradio header image, twitter:creator "@Gradio"). Link previews read the served HTML, so a small
ASGI middleware rewrites the page itself: every og:/twitter: meta tag in the head is removed and
DarkCrawl's are put right after the charset tag. Only GET "/" HTML responses are touched; the
body and every other response pass through unchanged.
"""

import html
import re
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[MutableMapping[str, Any], Receive, Send], Awaitable[None]]

_SHARE_META = re.compile(
    r'<meta\s+(?:property="og:[^"]*"|name="twitter:[^"]*")[^>]*>\s*', re.IGNORECASE
)
_CHARSET = re.compile(r"<meta\s+charset=[^>]*>", re.IGNORECASE)
PAGE_PATHS = {"", "/"}


def share_tags(*, title: str, description: str, image: str) -> str:
    """The tags a link preview reads. No twitter:creator: the page has no Twitter account."""

    def meta(kind: str, key: str, value: str) -> str:
        return f'<meta {kind}="{key}" content="{html.escape(value, quote=True)}">'

    return "".join(
        [
            meta("property", "og:type", "website"),
            meta("property", "og:site_name", "DarkCrawl"),
            meta("property", "og:title", title),
            meta("property", "og:description", description),
            meta("property", "og:image", image),
            meta("property", "og:image:width", "1200"),
            meta("property", "og:image:height", "630"),
            meta("name", "twitter:card", "summary_large_image"),
            meta("name", "twitter:title", title),
            meta("name", "twitter:description", description),
            meta("name", "twitter:image", image),
        ]
    )


def rewrite_head(page: str, tags: str) -> str:
    """Remove every og:/twitter: meta tag from the head and put `tags` after the charset tag."""
    head, sep, rest = page.partition("</head>")
    if not sep:
        return page
    head = _SHARE_META.sub("", head)
    charset = _CHARSET.search(head)
    at = charset.end() if charset else head.find(">", head.lower().find("<head")) + 1
    return head[:at] + tags + head[at:] + sep + rest


class ShareMetaMiddleware:
    """Rewrites the share tags of the page at "/" (see the module docstring)."""

    def __init__(self, app: ASGIApp, *, tags: str) -> None:
        self.app = app
        self.tags = tags

    async def __call__(self, scope: MutableMapping[str, Any], receive: Receive, send: Send) -> None:
        page = scope.get("type") == "http" and scope.get("method") == "GET"
        if not page or scope.get("path") not in PAGE_PATHS:
            await self.app(scope, receive, send)
            return
        start: Message | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def capture(message: Message) -> None:
            nonlocal start, passthrough
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                html_page = headers.get(b"content-type", b"").startswith(b"text/html")
                passthrough = not html_page or b"content-encoding" in headers
                if passthrough:
                    await send(message)
                else:
                    start = message
                return
            if passthrough or message["type"] != "http.response.body" or start is None:
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = rewrite_head(b"".join(chunks).decode("utf-8"), self.tags).encode("utf-8")
            kept = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
            await send({**start, "headers": [*kept, (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self.app(scope, receive, capture)

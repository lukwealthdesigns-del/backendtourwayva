"""Response compression: Brotli when the optional ``brotli-asgi`` package is installed, otherwise gzip.

Streaming responses (server-sent events for the Companion chat, voice and notifications) are never compressed: a compressor would hold
tokens back until its buffer fills, which is exactly what streaming is meant to avoid.
"""
from __future__ import annotations

from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

try:  # optional: pip install -r requirements-optional.txt
    from brotli_asgi import BrotliMiddleware as _Compressor
    _KW = {"quality": 4}
except Exception:  # noqa: BLE001
    _Compressor = GZipMiddleware
    _KW = {"compresslevel": 5}


def _is_stream(scope: Scope) -> bool:
    if scope["path"].endswith("/stream"):
        return True
    return any(k == b"accept" and b"text/event-stream" in v for k, v in scope.get("headers", []))


class SelectiveCompressionMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 800) -> None:
        self.app = app
        self.compressed = _Compressor(app, minimum_size=minimum_size, **_KW)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not _is_stream(scope):
            await self.compressed(scope, receive, send)
        else:
            await self.app(scope, receive, send)

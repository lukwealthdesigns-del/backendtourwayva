"""
Size limit for request bodies that do not declare a Content-Length (chunked uploads).

Declared sizes are rejected earlier, in app/main.py. Without a declared size the
body is read here, counted, and handed on unchanged if it is within the limit.
"""
from __future__ import annotations

from starlette.responses import JSONResponse


class UndeclaredBodyLimit:
    def __init__(self, app, *, max_bytes):
        self.app = app
        self.max_bytes = max_bytes      # callable, so a changed setting applies without a restart

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if b"content-length" in headers:
            return await self.app(scope, receive, send)

        limit, size, messages = self.max_bytes(), 0, []
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > limit:
                response = JSONResponse(status_code=413, content={
                    "error_code": "payload_too_large", "message": "Request body is too large.",
                    "request_id": None, "details": {},
                })
                return await response(scope, receive, send)
            if not message.get("more_body", False):
                break

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)

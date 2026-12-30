"""
Keep the long-lived refresh token in an HttpOnly cookie, out of reach of page scripts.

Opt-in on both sides: AUTH_COOKIE_ENABLED here, and the web app sends
"X-Auth-Cookie: 1". For those requests, any refresh token in an /auth response
is moved into the cookie and the body says "cookie" instead; /auth/refresh and
/auth/logout get the real token put back from the cookie. Other clients (and
native apps) are unaffected.

The cookie is SameSite=Lax, so the web app and API must be on the same site
(for example app.example.com and api.example.com, or one domain with a proxy).
The required custom header means another site cannot use the cookie (CSRF).
"""
from __future__ import annotations

import json
from http.cookies import SimpleCookie

from app.core.config import settings

COOKIE = "tw_refresh"
PLACEHOLDER = "cookie"
_PREFIX = "/api/v1/auth/"
_READS_COOKIE = (_PREFIX + "refresh", _PREFIX + "logout")
_ENDS_SESSION = (_PREFIX + "logout", _PREFIX + "logout-all")


def _set_cookie(value: str) -> bytes:
    max_age = settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 86400 if value else 0
    secure = "" if settings.ENVIRONMENT in ("development", "testing") else "; Secure"
    return f"{COOKIE}={value}; Path={_PREFIX}; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}".encode()


def _tokens_holder(body):
    """The dict that carries refresh_token: the body itself or body['tokens']."""
    if not isinstance(body, dict):
        return None
    for holder in (body, body.get("tokens")):
        if isinstance(holder, dict) and isinstance(holder.get("refresh_token"), str):
            return holder
    return None


class AuthCookie:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not settings.AUTH_COOKIE_ENABLED or scope["method"] != "POST"
                or not scope["path"].startswith(_PREFIX) or dict(scope["headers"]).get(b"x-auth-cookie") != b"1"):
            return await self.app(scope, receive, send)

        path = scope["path"].rstrip("/")
        if path in _READS_COOKIE:
            scope, receive = await self._with_cookie_token(scope, receive)

        start, chunks = None, []

        async def capture(message):
            nonlocal start
            if message["type"] == "http.response.start":
                start = message
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(chunks)
            headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
            if 200 <= start["status"] < 300:
                try:
                    data = json.loads(body)
                except ValueError:
                    data = None
                holder = _tokens_holder(data)
                if holder is not None:
                    headers.append((b"set-cookie", _set_cookie(holder["refresh_token"])))
                    holder["refresh_token"] = PLACEHOLDER
                    body = json.dumps(data).encode()
                elif path in _ENDS_SESSION:
                    headers.append((b"set-cookie", _set_cookie("")))
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, capture)

    async def _with_cookie_token(self, scope, receive):
        raw, more = b"", True
        while more:
            message = await receive()
            raw += message.get("body", b"")
            more = message.get("more_body", False)
            if len(raw) > 16_384:
                break
        jar = SimpleCookie(dict(scope["headers"]).get(b"cookie", b"").decode("latin-1"))
        try:
            data = json.loads(raw or b"{}")
            # A real token in the body (a session from before cookies were switched on) is used as it is.
            if data.get("refresh_token") in (None, "", PLACEHOLDER) and COOKIE in jar:
                data["refresh_token"] = jar[COOKIE].value
                raw = json.dumps(data).encode()
        except (ValueError, AttributeError):
            pass
        headers = [(k, v) for k, v in scope["headers"] if k != b"content-length"]
        headers.append((b"content-length", str(len(raw)).encode()))
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}

        return {**scope, "headers": headers}, replay

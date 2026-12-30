"""
Two-factor sign-in with an authenticator app (TOTP, RFC 6238).

The shared secret is stored encrypted with a key derived from SECRET_KEY, so
changing SECRET_KEY means everyone has to set two-factor up again. Recovery
codes are stored hashed and work once each.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

PERIOD = 30
DIGITS = 6


def _fernet() -> Fernet:
    key = hashlib.sha256(b"tourwayva-totp:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(stored: str) -> Optional[str]:
    try:
        return _fernet().decrypt(stored.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, *, now: Optional[float] = None) -> Optional[int]:
    """The time step the code belongs to (one step of clock drift allowed either way)."""
    current = int((time.time() if now is None else now) // PERIOD)
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            return step
    return None


def otpauth_url(secret: str, account: str) -> str:
    return f"otpauth://totp/TourWayva:{quote(account)}?secret={secret}&issuer=TourWayva&digits={DIGITS}&period={PERIOD}"


def _digest(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def new_recovery_codes(count: int = 8) -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to store)."""
    codes = ["-".join((secrets.token_hex(3), secrets.token_hex(3))) for _ in range(count)]
    return codes, [_digest(c) for c in codes]


def verify(user, code: Optional[str]) -> bool:
    """Check a sign-in code and consume it. The caller saves the user."""
    if not code or not user.totp_secret:
        return False
    code = code.strip()
    if code.isdigit() and len(code) == DIGITS:
        secret = decrypt(user.totp_secret)
        step = matching_step(secret, code) if secret else None
        if step is None or (user.totp_last_step is not None and step <= user.totp_last_step):
            return False                      # wrong, or already used
        user.totp_last_step = step
        return True
    wanted = _digest(code)
    remaining = list(user.totp_recovery_codes or [])
    if wanted in remaining:
        remaining.remove(wanted)
        user.totp_recovery_codes = remaining
        return True
    return False


def is_enabled(user) -> bool:
    return getattr(user, "totp_enabled_at", None) is not None


def enable(user) -> list[str]:
    codes, hashes = new_recovery_codes()
    user.totp_recovery_codes = hashes
    user.totp_enabled_at = datetime.now(timezone.utc)
    return codes


def disable(user) -> None:
    user.totp_secret = user.totp_enabled_at = user.totp_last_step = user.totp_recovery_codes = None

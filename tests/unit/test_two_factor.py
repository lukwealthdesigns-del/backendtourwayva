import base64
from types import SimpleNamespace as NS

from app.modules.auth import mfa


def _user():
    return NS(totp_secret=None, totp_enabled_at=None, totp_last_step=None, totp_recovery_codes=None)


def test_matches_the_published_test_vector():
    secret = base64.b32encode(b"12345678901234567890").decode()     # RFC 6238 appendix B
    assert mfa.code_at(secret, 59 // 30) == "287082"


def test_a_code_works_once_and_recovery_codes_too():
    user, secret = _user(), mfa.new_secret()
    user.totp_secret = mfa.encrypt(secret)
    assert secret not in user.totp_secret
    import time
    code = mfa.code_at(secret, int(time.time() // 30))
    assert mfa.verify(user, code) and not mfa.verify(user, code)
    codes = mfa.enable(user)
    assert mfa.verify(user, codes[0].upper()) and not mfa.verify(user, codes[0])
    assert len(user.totp_recovery_codes) == len(codes) - 1
    assert not mfa.verify(user, "000000x")

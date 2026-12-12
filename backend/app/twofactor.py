"""
Two-factor sign-in with an authenticator app (TOTP, RFC 6238: 6 digits, 30 seconds, SHA-1, which is
what Google Authenticator, 1Password, Authy and the rest expect), one-time recovery codes for a lost
phone, and the QR code that sets the app up.

The shared secret is stored encrypted with a key derived from SECRET_KEY for this job alone (see keys.py).
When SECRET_KEY changes, keep the old one in SECRET_KEY_PREVIOUS: the secret still opens, and is re-sealed
with the new key at the next sign-in (or at once with `python -m app.manage reseal`).
Recovery codes are stored as SHA-256 hashes: they're random, so a fast hash is enough.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote, urlencode

import segno
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from . import keys

ISSUER = "SYNTRO Capital"
DIGITS = 6
STEP = 30
WINDOW = 1                   # steps either side accepted, for clock drift
RECOVERY_COUNT = 10
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0/o, 1/l/i


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def code_at(secret: str, step: int) -> str:
    mac = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    n = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS
    return str(n).zfill(DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP)


def verify(secret: str, code: str, last_step: int | None = None, now: float | None = None) -> int | None:
    """The time step the code matches, or None. A step at or before last_step is refused (no replay)."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != DIGITS:
        return None
    here = current_step(now)
    for step in range(here - WINDOW, here + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": STEP})


def qr_svg(uri: str) -> str:
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, border=2, xmldecl=False, svgns=True,
                                    dark="#0a2540", light="#ffffff", title="Authenticator setup code")
    return buf.getvalue().decode()


# ---------- the secret at rest ----------
def _fernet() -> MultiFernet:
    """Seals with the current key; opens anything sealed with it, an earlier SECRET_KEY or the old scheme."""
    secrets_ = keys.secrets_in_use()
    return MultiFernet([Fernet(keys.fernet_key(s)) for s in secrets_] + [Fernet(keys.legacy_fernet_key(s)) for s in secrets_])


def seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def unseal(sealed: str | None) -> str | None:
    if not sealed:
        return None
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except InvalidToken:
        return None


def is_current(sealed: str | None) -> bool:
    """Sealed with today's key (False: re-seal it)."""
    if not sealed:
        return True
    try:
        Fernet(keys.fernet_key(keys.secrets_in_use()[0])).decrypt(sealed.encode())
        return True
    except InvalidToken:
        return False


def reseal(sealed: str | None) -> str | None:
    """The same secret, sealed with today's key (None if it can't be opened with any key)."""
    secret = unseal(sealed)
    return seal(secret) if secret else None


# ---------- recovery codes ----------
def new_recovery_codes() -> list[str]:
    return ["-".join("".join(secrets.choice(_ALPHABET) for _ in range(5)) for _ in range(2)) for _ in range(RECOVERY_COUNT)]


def _norm(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


def hash_code(code: str) -> str:
    return hashlib.sha256(_norm(code).encode()).hexdigest()


def looks_like_recovery(code: str) -> bool:
    return len(_norm(code)) == 10 and not _norm(code).isdigit()


def use_recovery(hashes: list[str] | None, code: str) -> list[str] | None:
    """The remaining hashes once the code is used, or None if it isn't one of them."""
    h = hash_code(code)
    left = list(hashes or [])
    for i, x in enumerate(left):
        if hmac.compare_digest(x, h):
            del left[i]
            return left
    return None

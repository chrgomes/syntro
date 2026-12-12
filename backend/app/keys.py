"""
One key for each job, all derived from SECRET_KEY: signing sessions, sealing the two-factor secret,
signing contact-form tokens, hashing visitors' IP addresses. Knowing one doesn't give the others.

Changing SECRET_KEY: put the old value in SECRET_KEY_PREVIOUS and the new one in SECRET_KEY. Anything
made with an old key still checks out (sessions, the two-factor secret, form tokens) while new things
use the new key; `python -m app.manage reseal` re-encrypts the two-factor secret right away. Once every
old session has run out (TOKEN_TTL_MINUTES), SECRET_KEY_PREVIOUS can be emptied.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

from .config import settings

JWT = "session-tokens"
TOTP = "two-factor-secret"
FORM = "contact-form"
IP = "ip-hash"


def derive(purpose: str, secret: str | None = None) -> bytes:
    """A 32-byte key for one purpose (HMAC-SHA256 of the purpose, keyed with the secret)."""
    return hmac.new((secret if secret is not None else settings.secret_key).encode(),
                    f"syntro:{purpose}".encode(), hashlib.sha256).digest()


def secrets_in_use() -> list[str]:
    """The current SECRET_KEY first, then earlier ones still accepted."""
    out = [settings.secret_key]
    out += [k for k in settings.previous_secret_keys if k and k not in out]
    return out


def all_derived(purpose: str) -> list[bytes]:
    return [derive(purpose, s) for s in secrets_in_use()]


def fernet_key(secret: str) -> bytes:
    return base64.urlsafe_b64encode(derive(TOTP, secret))


def legacy_fernet_key(secret: str) -> bytes:
    """How the two-factor secret was sealed before keys were split by job (still read, never written)."""
    return base64.urlsafe_b64encode(hashlib.sha256(b"syntro-2fa:" + secret.encode()).digest())

"""Contact-form spam protection: signed timing tokens, honeypot, per-IP rate limit."""
import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from . import keys
from .config import settings


def _sign(ts: str, key: bytes | None = None) -> str:
    return hmac.new(key or keys.derive(keys.FORM), f"contact:{ts}".encode(), hashlib.sha256).hexdigest()


def issue_form_token() -> str:
    ts = str(int(time.time()))
    return f"{ts}.{_sign(ts)}"


def check_form_token(token: str) -> str | None:
    """Return an error reason, or None if the token is valid and old enough."""
    try:
        ts, sig = token.split(".", 1)
        issued = int(ts)
    except ValueError:
        return "invalid"
    if not any(hmac.compare_digest(sig, _sign(ts, k)) for k in keys.all_derived(keys.FORM)):
        return "invalid"
    age = time.time() - issued
    if age < settings.min_form_seconds:
        return "too_fast"
    if age > settings.max_form_age_seconds:
        return "expired"
    return None


def client_ip(request: Request) -> str:
    if settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def hash_ip(ip: str) -> str:
    # Stored instead of the raw IP address, for abuse review without keeping personal data.
    return hmac.new(keys.derive(keys.IP), ip.encode(), hashlib.sha256).hexdigest()


class RateLimiter:
    """In-memory sliding window. Use Redis instead when running several API instances."""

    def __init__(self, limit: int, window_seconds: int = 3600):
        self.limit, self.window = limit, window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


contact_limiter = RateLimiter(settings.rate_limit_per_hour)
login_limiter = RateLimiter(10, 900)
mfa_limiter = RateLimiter(10, 900)          # second-step codes, per IP and per account
reset_limiter = RateLimiter(5, 3600)        # reset emails asked for, per IP and per address

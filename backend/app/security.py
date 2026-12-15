"""
Password hashing (PBKDF2-SHA256, standard library) and admin sessions.

A session is a row in admin_sessions plus a signed token (JWT) that names it. The token alone isn't
enough: the row must still be open, so signing out, "sign out everywhere", a password change and
IDLE_TIMEOUT_MINUTES without use all end a session on the server, not just in the browser.

Requests sent on a timer (quote refreshes, the unread count) carry `X-Syntro-Background: 1` while
nobody is using the page, so they don't keep an unattended session alive.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import audit, keys
from .config import settings
from .db import get_db
from .models import AdminSession, AdminUser, now

ITERATIONS = 600_000          # OWASP's 2023 figure for PBKDF2-SHA256; older hashes are upgraded at sign-in
MFA_TTL_MINUTES = 5
TOUCH_EVERY = timedelta(seconds=30)      # how often "last used" is written, at most
BACKGROUND_HEADER = "x-syntro-background"
ENDED_HEADER = "X-Session-Ended"
_bearer = HTTPBearer(auto_error=False)


# ---------- passwords ----------
def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    try:
        algo, iters, _, _ = stored.split("$")
        return algo != "pbkdf2_sha256" or int(iters) < ITERATIONS
    except ValueError:
        return True


@functools.lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(16))


def check_password(user: AdminUser | None, password: str) -> bool:
    """Takes as long for an unknown email as for a wrong password, so timing doesn't reveal which emails exist."""
    if user is None:
        verify_password(password, _dummy_hash())
        return False
    return verify_password(password, user.password_hash)


# ---------- tokens ----------
def _sign(payload: dict) -> str:
    return jwt.encode(payload, keys.derive(keys.JWT), algorithm="HS256")


def _decode(token: str) -> dict | None:
    for key in keys.all_derived(keys.JWT):          # the current SECRET_KEY, then earlier ones still accepted
        try:
            return jwt.decode(token, key, algorithms=["HS256"])
        except jwt.InvalidSignatureError:
            continue
        except jwt.PyJWTError:
            return None
    return None


def create_token(user: AdminUser, session: AdminSession) -> str:
    exp = session.expires_at.replace(tzinfo=timezone.utc)
    return _sign({"sub": str(user.id), "sid": session.id, "exp": exp, "scope": "admin", "ver": user.session_version or 1})


def create_mfa_token(user: AdminUser, device_hash: str | None = None) -> str:
    """Proof the password was right, good for one thing only: the second step, within a few minutes."""
    exp = datetime.now(timezone.utc) + timedelta(minutes=MFA_TTL_MINUTES)
    payload = {"sub": str(user.id), "exp": exp, "scope": "mfa", "ver": user.session_version or 1}
    if device_hash:
        payload["dev"] = device_hash
    return _sign(payload)


def token_claims(token: str, scope: str) -> dict | None:
    payload = _decode(token)
    return payload if payload and payload.get("scope") == scope else None


def user_from_token(db: Session, token: str, scope: str) -> AdminUser | None:
    """The active user a token of this scope names, if it hasn't been revoked (password change, sign out everywhere)."""
    payload = token_claims(token, scope)
    if not payload:
        return None
    try:
        user = db.get(AdminUser, int(payload.get("sub", 0)))
    except (TypeError, ValueError):
        return None
    if not user or not user.is_active or payload.get("ver", 1) != (user.session_version or 1):
        return None
    return user


# ---------- sessions ----------
def device_hash(device: str | None) -> str | None:
    """The browser's own random id (kept in its storage), hashed: tells a new browser from a known one."""
    device = (device or "").strip()
    return hashlib.sha256(f"device:{device}".encode()).hexdigest() if 16 <= len(device) <= 100 else None


def open_session(db: Session, user: AdminUser, ip_hash: str, user_agent: str, device: str | None) -> AdminSession:
    s = AdminSession(id=secrets.token_hex(16), user_id=user.id, created_at=now(), last_seen_at=now(),
                     expires_at=now() + timedelta(minutes=settings.token_ttl_minutes),
                     user_agent=user_agent[:255], ip_hash=ip_hash, device_hash=device)
    db.add(s)
    return s


def end_sessions(db: Session, user: AdminUser, reason: str, keep: str | None = None) -> None:
    """Ends every open session of this user (but `keep`)."""
    stmt = update(AdminSession).where(AdminSession.user_id == user.id, AdminSession.ended_at.is_(None))
    if keep:
        stmt = stmt.where(AdminSession.id != keep)
    db.execute(stmt.values(ended_at=now(), end_reason=reason))


def is_idle(s: AdminSession, at: datetime | None = None) -> bool:
    if not settings.idle_timeout_minutes:
        return False
    return (at or now()) - s.last_seen_at > timedelta(minutes=settings.idle_timeout_minutes)


def session_open(s: AdminSession | None) -> bool:
    return bool(s and not s.ended_at and s.expires_at > now() and not is_idle(s))


def needs_two_factor(user: AdminUser) -> bool:
    """Two-factor sign-in is required (REQUIRE_2FA) and this account hasn't turned it on yet."""
    return settings.require_2fa and not user.totp_secret


# Open while two-factor is required but still off: enough to turn it on (Account), and to sign out.
SETUP_2FA_PATHS = ("/api/admin/account", "/api/admin/me", "/api/admin/logout")
SETUP_HEADER = "X-Syntro-Setup"


def session_reply(token: str, s: AdminSession, user: AdminUser) -> dict:
    reply = {"access_token": token, "token_type": "bearer",
             "expires_in": max(0, int((s.expires_at - now()).total_seconds())),
             "idle_timeout": settings.idle_timeout_minutes * 60}
    if needs_two_factor(user):
        reply["setup_2fa"] = True
    return reply


def _unauthorized(reason: str = "") -> HTTPException:
    headers = {"WWW-Authenticate": "Bearer"}
    if reason:
        headers[ENDED_HEADER] = reason
    detail = "Signed out after a while without activity." if reason == "idle" else "Not authenticated"
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers)


def require_admin(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AdminUser:
    claims = token_claims(creds.credentials, "admin") if creds else None
    user = user_from_token(db, creds.credentials, "admin") if claims else None
    s = db.get(AdminSession, str(claims.get("sid", ""))) if user else None
    if not user or not s or s.user_id != user.id:
        raise _unauthorized()
    if s.ended_at or s.expires_at <= now():
        raise _unauthorized(s.end_reason or "expired")
    if is_idle(s):
        s.ended_at, s.end_reason = now(), "idle"
        audit.record(db, "session_idle", user=user, request=request, session_id=s.id, commit=False)
        db.commit()
        raise _unauthorized("idle")
    if request.headers.get(BACKGROUND_HEADER) != "1" and now() - s.last_seen_at >= TOUCH_EVERY:
        s.last_seen_at = now()
        db.commit()
    request.state.admin_id, request.state.session_id = user.id, s.id
    path = request.url.path
    if needs_two_factor(user) and not any(path == p or path.startswith(p + "/") for p in SETUP_2FA_PATHS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Turn on two-factor sign-in (Account) to open the rest of the admin.",
                            {SETUP_HEADER: "2fa"})
    return user


def current_session_id(request: Request) -> str | None:
    return getattr(request.state, "session_id", None)


def open_sessions(db: Session, user: AdminUser) -> list[AdminSession]:
    rows = db.scalars(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.ended_at.is_(None))
                      .order_by(AdminSession.last_seen_at.desc())).all()
    return [s for s in rows if session_open(s)]

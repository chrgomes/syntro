"""Password hashing (PBKDF2, standard library) and JWT admin sessions."""
import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AdminUser

_ITER = 390_000
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


MFA_TTL_MINUTES = 5


def create_token(user: AdminUser) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_ttl_minutes)
    return jwt.encode({"sub": str(user.id), "exp": exp, "scope": "admin", "ver": user.session_version or 1},
                      settings.secret_key, algorithm="HS256")


def create_mfa_token(user: AdminUser) -> str:
    """Proof the password was right, good for one thing only: the second step, within a few minutes."""
    exp = datetime.now(timezone.utc) + timedelta(minutes=MFA_TTL_MINUTES)
    return jwt.encode({"sub": str(user.id), "exp": exp, "scope": "mfa", "ver": user.session_version or 1},
                      settings.secret_key, algorithm="HS256")


def user_from_token(db: Session, token: str, scope: str) -> AdminUser | None:
    """The active user a token of this scope names, if it hasn't been revoked (password change, sign out everywhere)."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if payload.get("scope") != scope:
        return None
    try:
        user = db.get(AdminUser, int(payload.get("sub", 0)))
    except (TypeError, ValueError):
        return None
    if not user or not user.is_active or payload.get("ver", 1) != (user.session_version or 1):
        return None
    return user


def require_admin(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AdminUser:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", {"WWW-Authenticate": "Bearer"})
    user = user_from_token(db, creds.credentials, "admin") if creds else None
    if not user:
        raise unauthorized
    return user

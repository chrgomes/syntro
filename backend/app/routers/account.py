"""
Signing in safely: the second step of a two-factor sign-in, the admin's own account (password,
two-factor, recovery codes, sign out everywhere), and password reset by email.

  POST /api/admin/login/2fa                     {mfa_token, code}: a code from the app, or a recovery code
  POST /api/admin/password/forgot               {email}: emails a reset link (the same answer either way)
  GET  /api/admin/password/reset?token=         is the link still good, and does it need a code
  POST /api/admin/password/reset                {token, password, code?}
  GET  /api/admin/account                       two-factor on or off, recovery codes left, email set up
  POST /api/admin/account/password              {current, password}: change it; signs out other sessions
  POST /api/admin/account/sign-out-everywhere   ends every session but this one
  POST /api/admin/account/2fa/setup             {password}: a new secret and its QR code
  POST /api/admin/account/2fa/enable            {code}: turns it on; returns the recovery codes, shown once
  POST /api/admin/account/2fa/disable           {password, code}
  POST /api/admin/account/2fa/recovery-codes    {password, code}: a fresh set (the old ones stop working)
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import twofactor as tf
from ..config import settings
from ..db import get_db
from ..mailer import digest_configured, send_password_reset, send_security_notice
from ..models import AdminUser, PasswordReset, now
from ..security import create_token, hash_password, require_admin, user_from_token, verify_password
from ..spam import client_ip, mfa_limiter, reset_limiter

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin: account"])

MIN_PASSWORD = 12
FORGOT_REPLY = {"message": "If that address belongs to the admin, a reset link is on its way. It works for "
                           f"{settings.reset_ttl_minutes} minutes."}


class SecondStepIn(BaseModel):
    mfa_token: str = Field(max_length=2000)
    code: str = Field(min_length=6, max_length=20)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(max_length=200)
    code: str | None = Field(default=None, max_length=20)


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    password: str = Field(max_length=200)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=200)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class PasswordAndCode(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field(min_length=6, max_length=20)


# ---------- helpers ----------
def password_problem(password: str, email: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(set(password)) < 5:
        return "That password is too repetitive."
    if password.strip().lower() in (email.lower(), email.split("@")[0].lower()):
        return "Don't use your email address as the password."
    return None


def _session(user: AdminUser) -> dict:
    return {"access_token": create_token(user), "token_type": "bearer", "expires_in": settings.token_ttl_minutes * 60}


def check_code(db: Session, user: AdminUser, code: str) -> str | None:
    """'app' or 'recovery' if the code is good (and spends it), else None. Commits."""
    secret = tf.unseal(user.totp_secret)
    if secret:
        step = tf.verify(secret, code, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            db.commit()
            return "app"
    if tf.looks_like_recovery(code):
        left = tf.use_recovery(user.recovery_codes, code)
        if left is not None:
            user.recovery_codes = left
            db.commit()
            return "recovery"
    return None


def _need_password(user: AdminUser, password: str) -> None:
    if not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That password isn't right.")


def _need_code(db: Session, user: AdminUser, code: str) -> str:
    if not mfa_limiter.allow(f"user:{user.id}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many codes tried. Try again in 15 minutes.")
    used = check_code(db, user, code)
    if not used:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That code isn't right (or was already used).")
    return used


def _set_password(db: Session, user: AdminUser, password: str) -> None:
    user.password_hash = hash_password(password)
    user.password_changed_at = now()
    user.session_version = (user.session_version or 1) + 1        # every other session ends
    db.execute(update(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
               .values(used_at=now()))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _reset_row(db: Session, token: str) -> PasswordReset | None:
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == _token_hash(token)))
    if not row or row.used_at or row.expires_at < now():
        return None
    return row


def account_out(user: AdminUser) -> dict:
    return {"email": user.email, "twoFactor": bool(user.totp_secret), "settingUp": bool(user.totp_pending),
            "recoveryCodesLeft": len(user.recovery_codes or []) if user.totp_secret else 0,
            "passwordChangedAt": user.password_changed_at.isoformat() + "Z" if user.password_changed_at else None,
            "emailConfigured": digest_configured(), "minPassword": MIN_PASSWORD}


# ---------- sign-in, second step ----------
@router.post("/login/2fa")
def second_step(body: SecondStepIn, request: Request, db: Session = Depends(get_db)):
    if not mfa_limiter.allow(f"ip:{client_ip(request)}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many codes tried. Try again in 15 minutes.")
    user = user_from_token(db, body.mfa_token, "mfa")
    if not user or not user.totp_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This sign-in has expired. Enter your password again.")
    used = _need_code(db, user, body.code)
    out = _session(user)
    out["recoveryCodesLeft"] = len(user.recovery_codes or [])
    if used == "recovery":
        out["usedRecoveryCode"] = True
    return out


# ---------- password reset ----------
@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot(body: ForgotIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not reset_limiter.allow(f"ip:{client_ip(request)}") or not reset_limiter.allow(f"email:{email}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many reset requests. Try again in an hour.")
    if not digest_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Email isn't set up on this server, so no link can be sent. On the computer running the "
                            "API, run: python -m app.manage reset-password")
    user = db.scalar(select(AdminUser).where(AdminUser.email == email))
    if user and user.is_active:
        token = secrets.token_urlsafe(32)
        db.add(PasswordReset(user_id=user.id, token_hash=_token_hash(token),
                             expires_at=now() + timedelta(minutes=settings.reset_ttl_minutes)))
        db.commit()
        link = f"{settings.site_url}/admin/reset-password?token={token}"
        background.add_task(send_password_reset, user.email, link, settings.reset_ttl_minutes)   # same timing either way
    return FORGOT_REPLY


@router.get("/password/reset")
def reset_check(token: str, db: Session = Depends(get_db)):
    row = _reset_row(db, token)
    if not row:
        return {"valid": False, "needsCode": False}
    user = db.get(AdminUser, row.user_id)
    return {"valid": bool(user and user.is_active), "needsCode": bool(user and user.totp_secret), "minPassword": MIN_PASSWORD}


@router.post("/password/reset")
def reset(body: ResetIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    if not mfa_limiter.allow(f"ip:{client_ip(request)}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in 15 minutes.")
    row = _reset_row(db, body.token)
    user = db.get(AdminUser, row.user_id) if row else None
    if not row or not user or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link has expired or was already used. Ask for a new one.")
    problem = password_problem(body.password, user.email)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    if user.totp_secret:            # the email alone mustn't be enough to get in
        if not body.code:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Enter a code from your authenticator app or a recovery code.")
        _need_code(db, user, body.code)
    _set_password(db, user, body.password)
    row.used_at = now()
    db.commit()
    background.add_task(send_security_notice, user.email, "Your password was reset")
    return {"message": "Password changed. Sign in with the new one."}


# ---------- the signed-in admin's account ----------
@router.get("/account")
def get_account(user: AdminUser = Depends(require_admin)):
    return account_out(user)


@router.post("/account/password")
def change_password(body: PasswordIn, background: BackgroundTasks, user: AdminUser = Depends(require_admin),
                    db: Session = Depends(get_db)):
    _need_password(user, body.current)
    problem = password_problem(body.password, user.email)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    if verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That's the password you have now.")
    _set_password(db, user, body.password)
    db.commit()
    background.add_task(send_security_notice, user.email, "Your password was changed")
    return {**_session(user), "account": account_out(user)}          # this tab stays signed in


@router.post("/account/sign-out-everywhere")
def sign_out_everywhere(user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
    user.session_version = (user.session_version or 1) + 1
    db.commit()
    return _session(user)


@router.post("/account/2fa/setup")
def setup_2fa(body: PasswordOnly, user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
    _need_password(user, body.password)
    if user.totp_secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on. Turn it off first to use another app.")
    secret = tf.new_secret()
    user.totp_pending = tf.seal(secret)
    db.commit()
    uri = tf.otpauth_uri(secret, user.email)
    return {"secret": secret, "uri": uri, "qrSvg": tf.qr_svg(uri)}


@router.post("/account/2fa/enable")
def enable_2fa(body: CodeIn, background: BackgroundTasks, user: AdminUser = Depends(require_admin),
               db: Session = Depends(get_db)):
    secret = tf.unseal(user.totp_pending)
    if not secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the setup again: there's no new code waiting to be confirmed.")
    if not mfa_limiter.allow(f"user:{user.id}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many codes tried. Try again in 15 minutes.")
    step = tf.verify(secret, body.code)
    if step is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That code doesn't match. Check the phone's clock, then try the newest code.")
    codes = tf.new_recovery_codes()
    user.totp_secret, user.totp_pending, user.totp_last_step = tf.seal(secret), None, step
    user.recovery_codes = [tf.hash_code(c) for c in codes]
    user.session_version = (user.session_version or 1) + 1        # other sessions sign in again, with a code
    db.commit()
    background.add_task(send_security_notice, user.email, "Two-factor sign-in was turned on")
    return {**_session(user), "recoveryCodes": codes, "account": account_out(user)}


@router.post("/account/2fa/disable")
def disable_2fa(body: PasswordAndCode, background: BackgroundTasks, user: AdminUser = Depends(require_admin),
                db: Session = Depends(get_db)):
    if not user.totp_secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already off.")
    _need_password(user, body.password)
    _need_code(db, user, body.code)
    user.totp_secret = user.totp_pending = user.totp_last_step = None
    user.recovery_codes = None
    db.commit()
    background.add_task(send_security_notice, user.email, "Two-factor sign-in was turned off")
    return account_out(user)


@router.post("/account/2fa/recovery-codes")
def new_recovery_codes(body: PasswordAndCode, user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
    if not user.totp_secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Turn on two-factor sign-in first.")
    _need_password(user, body.password)
    _need_code(db, user, body.code)
    codes = tf.new_recovery_codes()
    user.recovery_codes = [tf.hash_code(c) for c in codes]
    db.commit()
    return {"recoveryCodes": codes, "account": account_out(user)}

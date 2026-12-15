"""
The sign-in rules shared by the password step, the code step and the account page: locking the account
after too many wrong passwords, opening a session, and the warning emails (new browser, account locked,
too many wrong codes).
"""
from __future__ import annotations

import math
import threading
from datetime import timedelta

from fastapi import BackgroundTasks, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import settings
from .mailer import send_security_notice
from .models import AdminSession, AdminUser, now
from .security import create_token, open_session, session_reply

MAX_LOCK = timedelta(hours=24)


def _in_thread(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def notify(background: BackgroundTasks | None, user: AdminUser, what: str, detail: str = "") -> None:
    """Emails the admin about it (if email is set up) without slowing the reply: after the response, or, when
    the request ends in an error (which drops background tasks), on a thread of its own."""
    if background is not None:
        background.add_task(send_security_notice, user.email, what, detail)
    else:
        _in_thread(send_security_notice, user.email, what, detail)


# ---------- lockout ----------
def minutes_locked(user: AdminUser) -> int:
    """Minutes left on a lock, 0 when not locked."""
    if not user.locked_until or user.locked_until <= now():
        return 0
    return max(1, math.ceil((user.locked_until - now()).total_seconds() / 60))


def refuse_if_locked(db: Session, user: AdminUser, request: Request) -> None:
    left = minutes_locked(user)
    if left:
        audit.record(db, "sign_in_blocked", user=user, request=request)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"This account is locked after too many wrong passwords. Try again in {left} "
                            f"minute{'s' if left != 1 else ''}, or reset the password.")


def wrong_password(db: Session, user: AdminUser, request: Request) -> None:
    """Counts a wrong password; enough in a row locks the account, each lock twice as long as the last."""
    user.failed_logins = (user.failed_logins or 0) + 1
    audit.record(db, "sign_in_failed", user=user, request=request, commit=False)
    if user.failed_logins >= settings.lockout_after:
        user.lockouts = (user.lockouts or 0) + 1
        length = min(timedelta(minutes=settings.lockout_minutes) * 2 ** (user.lockouts - 1), MAX_LOCK)
        user.locked_until, user.failed_logins = now() + length, 0
        minutes = int(length.total_seconds() // 60)
        audit.record(db, "account_locked", user=user, request=request, detail=f"{minutes} minutes", commit=False)
        notify(None, user, "Your account was locked",          # the request ends in an error: no background tasks
               f"{settings.lockout_after} wrong passwords in a row were entered, so sign-in is refused for "
               f"{minutes} minutes. Someone may be guessing your password.")
    db.commit()


def clear_failures(user: AdminUser) -> None:
    user.failed_logins, user.lockouts, user.locked_until = 0, 0, None


# ---------- sessions ----------
def start_session(db: Session, user: AdminUser, request: Request, background: BackgroundTasks,
                  device: str | None, how: str = "") -> dict:
    """Opens a session for this browser and returns the token reply. A browser not seen before gets an email."""
    ip_hash, agent = audit.request_info(request)
    known = device is not None and db.scalar(
        select(AdminSession.id).where(AdminSession.user_id == user.id, AdminSession.device_hash == device).limit(1))
    s = open_session(db, user, ip_hash, agent, device)
    db.flush()
    audit.record(db, "sign_in" if known else "sign_in_new_device", user=user, request=request, detail=how,
                 session_id=s.id, commit=False)
    db.commit()
    if not known:
        notify(background, user, "New sign-in to your admin account",
               f"Browser: {audit.browser_name(agent)}\nWhen: {now():%Y-%m-%d %H:%M} UTC\n\n({agent or 'no browser details'})")
    return session_reply(create_token(user, s), s, user)


def new_session_for(db: Session, user: AdminUser, request: Request) -> dict:
    """After the account's sessions were all ended (password change, sign out everywhere): a fresh one for this tab."""
    current = db.get(AdminSession, getattr(request.state, "session_id", "") or "")
    ip_hash, agent = audit.request_info(request)
    s = open_session(db, user, ip_hash, agent, current.device_hash if current else None)
    db.commit()
    return session_reply(create_token(user, s), s, user)

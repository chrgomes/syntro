"""
The audit log: sign-ins (and failed ones), account changes, sessions ended, imports and deletions.
Read on the Account page; kept AUDIT_KEEP_DAYS days. IP addresses are stored only as a keyed hash
(enough to tell "the same place as before" from "somewhere new"), like the contact form's.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .models import AdminSession, AdminUser, AuditEvent, now
from .spam import client_ip, hash_ip

log = logging.getLogger(__name__)

# What each action means, for people (the Account page has its own copy of these words)
ACTIONS = {
    "sign_in": "Signed in",
    "sign_in_new_device": "Signed in from a new browser",
    "sign_in_failed": "Wrong password",
    "sign_in_blocked": "Sign-in refused: account locked",
    "account_locked": "Account locked after too many wrong passwords",
    "code_failed": "Wrong sign-in code",
    "codes_blocked": "Too many wrong codes: codes refused for 15 minutes",
    "recovery_code_used": "Signed in with a recovery code",
    "sign_out": "Signed out",
    "session_idle": "Signed out after no activity",
    "session_ended": "Ended a session",
    "sign_out_everywhere": "Signed out everywhere",
    "password_changed": "Password changed",
    "password_reset_requested": "Password reset link asked for",
    "password_reset": "Password reset by email link",
    "two_factor_on": "Two-factor sign-in turned on",
    "two_factor_off": "Two-factor sign-in turned off",
    "recovery_codes_new": "New recovery codes made",
    "command_line": "Changed from the command line",
    "import": "Imported entries",
    "deleted": "Deleted",
}


def browser_name(ua: str) -> str:
    """Like "Firefox on Windows": enough to recognise a browser, without the version noise."""
    if not ua:
        return "an unknown browser"
    name = ("Edge" if "Edg/" in ua else "Opera" if "OPR/" in ua else "Firefox" if "Firefox/" in ua
            else "Chrome" if "Chrome/" in ua else "Safari" if "Safari/" in ua else "a browser")
    system = ("iOS" if "iPhone" in ua or "iPad" in ua else "Android" if "Android" in ua else "Windows" if "Windows" in ua
              else "macOS" if "Mac OS X" in ua or "Macintosh" in ua else "Linux" if "Linux" in ua else "")
    return f"{name} on {system}" if system else name


def request_info(request: Request | None) -> tuple[str, str]:
    """(IP hash, user agent) for a request; empty for the command line."""
    if request is None:
        return "", ""
    return hash_ip(client_ip(request)), (request.headers.get("user-agent") or "")[:255]


def record(db: Session, action: str, *, user: AdminUser | int | None = None, request: Request | None = None,
           detail: str = "", session_id: str | None = None, commit: bool = True) -> AuditEvent:
    ip_hash, agent = request_info(request)
    if session_id is None and request is not None:
        session_id = getattr(request.state, "session_id", None)
    event = AuditEvent(user_id=user.id if isinstance(user, AdminUser) else user, action=action, detail=detail[:500],
                       ip_hash=ip_hash, user_agent=agent, session_id=session_id)
    db.add(event)
    if commit:
        db.commit()
    return event


def recent(db: Session, user_id: int, action: str, minutes: int) -> bool:
    """Has this happened to this account in the last few minutes? (So a warning email goes once, not per try.)"""
    since = now() - timedelta(minutes=minutes)
    return db.scalar(select(AuditEvent.id).where(AuditEvent.user_id == user_id, AuditEvent.action == action,
                                                 AuditEvent.at >= since).limit(1)) is not None


def prune(db: Session) -> int:
    """Drops audit events past AUDIT_KEEP_DAYS and sessions that ended over 30 days ago."""
    cutoff = now() - timedelta(days=settings.audit_keep_days)
    n = db.execute(delete(AuditEvent).where(AuditEvent.at < cutoff)).rowcount or 0
    old = now() - timedelta(days=30)
    db.execute(delete(AdminSession).where(AdminSession.expires_at < old))
    db.execute(delete(AdminSession).where(AdminSession.ended_at.is_not(None), AdminSession.ended_at < old))
    db.commit()
    return n

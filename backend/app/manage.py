"""
Account recovery from the computer that runs the API, for when email isn't set up or the phone with
the authenticator app is lost along with the recovery codes. Whoever can run this already has the
database, so it asks for nothing else.

    python -m app.manage reset-password [EMAIL]   # asks for the new password twice
    python -m app.manage disable-2fa [EMAIL]      # turns two-factor sign-in off
    python -m app.manage sign-out-everywhere [EMAIL]
    python -m app.manage unlock [EMAIL]           # lifts a lock after too many wrong passwords
    python -m app.manage reseal                   # after changing SECRET_KEY: re-encrypts the two-factor secret

EMAIL defaults to ADMIN_EMAIL from backend/.env. The first three also end every signed-in session.
Each is written to the audit log.
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from . import audit
from . import twofactor as tf
from .config import settings
from .db import SessionLocal
from .models import AdminUser
from .routers.account import _set_password, password_problem
from .security import end_sessions
from .signin import clear_failures


def _user(db, email: str | None) -> AdminUser:
    email = (email or settings.admin_email).strip().lower()
    user = db.scalar(select(AdminUser).where(AdminUser.email == email)) if email else None
    if not user:
        sys.exit(f"No admin account for {email or '(no email given and ADMIN_EMAIL is empty)'}.")
    return user


def _reseal(db) -> None:
    """Re-encrypts every two-factor secret with today's SECRET_KEY (it opens with SECRET_KEY_PREVIOUS)."""
    moved = lost = 0
    for user in db.scalars(select(AdminUser)):
        for field in ("totp_secret", "totp_pending"):
            sealed = getattr(user, field)
            if not sealed or tf.is_current(sealed):
                continue
            fresh = tf.reseal(sealed)
            if fresh:
                setattr(user, field, fresh)
                moved += 1
            else:
                lost += 1
    db.commit()
    print(f"Re-encrypted {moved} two-factor secret(s) with the current SECRET_KEY.")
    if lost:
        print(f"{lost} couldn't be opened with SECRET_KEY or SECRET_KEY_PREVIOUS: put the old key back in "
              "SECRET_KEY_PREVIOUS, or turn two-factor off with: python -m app.manage disable-2fa")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.manage", description="Admin account recovery.")
    ap.add_argument("command", choices=["reset-password", "disable-2fa", "sign-out-everywhere", "unlock", "reseal"])
    ap.add_argument("email", nargs="?")
    args = ap.parse_args(argv)
    with SessionLocal() as db:
        if args.command == "reseal":
            _reseal(db)
            return
        user = _user(db, args.email)
        if args.command == "reset-password":
            pw = getpass.getpass("New password: ")
            if pw != getpass.getpass("Again: "):
                sys.exit("The two didn't match. Nothing changed.")
            problem = password_problem(pw, user.email)
            if problem:
                sys.exit(f"{problem} Nothing changed.")
            _set_password(db, user, pw)
            msg = "Password changed"
        elif args.command == "disable-2fa":
            user.totp_secret = user.totp_pending = user.totp_last_step = None
            user.recovery_codes = None
            user.session_version = (user.session_version or 1) + 1
            end_sessions(db, user, "two_factor_off")
            msg = "Two-factor sign-in turned off"
        elif args.command == "unlock":
            clear_failures(user)
            msg = "Unlocked"
        else:
            user.session_version = (user.session_version or 1) + 1
            end_sessions(db, user, "ended_elsewhere")
            msg = "Signed out everywhere"
        audit.record(db, "command_line", user=user, detail=msg, commit=False)
        db.commit()
        tail = "" if args.command == "unlock" else " Every session has ended: sign in again."
        print(f"{msg} for {user.email}.{tail}")


if __name__ == "__main__":
    main()

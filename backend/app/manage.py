"""
Account recovery from the computer that runs the API, for when email isn't set up or the phone with
the authenticator app is lost along with the recovery codes. Whoever can run this already has the
database, so it asks for nothing else.

    python -m app.manage reset-password [EMAIL]   # asks for the new password twice
    python -m app.manage disable-2fa [EMAIL]      # turns two-factor sign-in off
    python -m app.manage sign-out-everywhere [EMAIL]

EMAIL defaults to ADMIN_EMAIL from backend/.env. Each one also ends every signed-in session.
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .models import AdminUser
from .routers.account import _set_password, password_problem


def _user(db, email: str | None) -> AdminUser:
    email = (email or settings.admin_email).strip().lower()
    user = db.scalar(select(AdminUser).where(AdminUser.email == email)) if email else None
    if not user:
        sys.exit(f"No admin account for {email or '(no email given and ADMIN_EMAIL is empty)'}.")
    return user


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.manage", description="Admin account recovery.")
    ap.add_argument("command", choices=["reset-password", "disable-2fa", "sign-out-everywhere"])
    ap.add_argument("email", nargs="?")
    args = ap.parse_args(argv)
    with SessionLocal() as db:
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
            msg = "Two-factor sign-in turned off"
        else:
            user.session_version = (user.session_version or 1) + 1
            msg = "Signed out everywhere"
        db.commit()
        print(f"{msg} for {user.email}. Every session has ended: sign in again.")


if __name__ == "__main__":
    main()

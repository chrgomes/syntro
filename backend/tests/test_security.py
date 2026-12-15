"""Lockout, sessions (sign-out, idle timeout, ending one), per-job keys and changing SECRET_KEY, password
hash upgrades, the audit log, required two-factor, safe CSV exports, response headers and request size limits."""
import dataclasses
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from .test_api import client, fresh_db  # noqa: F401,I001  (pytest fixtures)
from .test_import import ACTIVITY  # noqa: I001

from app import keys, security, signin, spam  # noqa: E402
from app import twofactor as tf  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.manage import main as manage  # noqa: E402
from app.models import AdminSession, AdminUser, AuditEvent, now  # noqa: E402
from app.spam import login_limiter, mfa_limiter  # noqa: E402

EMAIL, PASSWORD = "admin@syntro.test", "correct-horse-battery"
A = "/api/admin"
DEVICE = "browser-one-0123456789abcdef"


@pytest.fixture(autouse=True)
def reset_limits():
    login_limiter.reset()
    mfa_limiter.reset()


@pytest.fixture
def notices(monkeypatch):
    sent = []
    monkeypatch.setattr(signin, "send_security_notice", lambda to, what, detail="": sent.append(what) or True)
    monkeypatch.setattr(signin, "_in_thread", lambda fn, *args: fn(*args))       # no race in the test
    return sent


def login(client, password=PASSWORD, device=DEVICE, email=EMAIL):
    return client.post(f"{A}/login", json={"email": email, "password": password, "device": device})


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def signed_in(client, device=DEVICE):
    r = login(client, device=device)
    assert r.status_code == 200, r.text
    return auth(r.json()["access_token"])


def user():
    with SessionLocal() as db:
        return db.scalar(select(AdminUser).where(AdminUser.email == EMAIL))


def actions():
    with SessionLocal() as db:
        return [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))]


def with_settings(monkeypatch, **changes):
    """The same settings with a few changed, everywhere that reads them."""
    from app import config
    new = dataclasses.replace(config.settings, **changes)
    for mod in ("app.config", "app.keys", "app.security", "app.signin", "app.main", "app.audit", "app.routers.account"):
        monkeypatch.setattr(sys.modules[mod], "settings", new)
    return new


# ---------- lockout ----------
def test_wrong_passwords_lock_the_account_for_longer_each_time(client, notices, monkeypatch):
    for _ in range(9):
        assert login(client, "wrong-password-here").status_code == 401
        login_limiter.reset()                         # the per-account lock is what's tested, not the per-IP limit
    r = login(client, "wrong-password-here")
    assert r.status_code == 401 and notices == ["Your account was locked"]
    login_limiter.reset()
    r = login(client)                                 # even the right password is refused while locked
    assert r.status_code == 429 and "15 minutes" in r.json()["detail"]
    assert "account_locked" in actions() and "sign_in_blocked" in actions()

    with SessionLocal() as db:                        # the lock runs out...
        u = db.scalar(select(AdminUser).where(AdminUser.email == EMAIL))
        u.locked_until = now() - timedelta(seconds=1)
        db.commit()
    for _ in range(10):                               # ...and the next one lasts twice as long
        login(client, "wrong-password-here")
        login_limiter.reset()
    assert login(client).json()["detail"].endswith("Try again in 30 minutes, or reset the password.")

    manage(["unlock"])                                # from the computer running the API
    login_limiter.reset()
    assert login(client).status_code == 200
    u = user()
    assert u.failed_logins == 0 and u.lockouts == 0 and u.locked_until is None
    assert actions()[-2:] == ["command_line", "sign_in_new_device"]


def test_a_right_password_clears_the_count(client):
    for _ in range(5):
        login(client, "wrong-password-here")
    assert user().failed_logins == 5
    assert login(client).status_code == 200 and user().failed_logins == 0


def test_unknown_email_is_refused_the_same_way_and_logged(client, monkeypatch):
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda p, h: calls.append(h) or real(p, h))
    r = login(client, email="nobody@syntro.test")
    assert r.status_code == 401 and r.json()["detail"] == "Incorrect email or password"
    assert len(calls) == 1 and calls[0] == security._dummy_hash()      # a full hash check, as for a real account
    with SessionLocal() as db:
        e = db.scalars(select(AuditEvent)).one()
        assert e.action == "sign_in_failed" and e.user_id is None and e.detail == "unknown email" and e.ip_hash


# ---------- password hashes ----------
def test_older_hashes_are_upgraded_at_sign_in(client):
    with SessionLocal() as db:
        u = db.scalar(select(AdminUser).where(AdminUser.email == EMAIL))
        u.password_hash = security.hash_password(PASSWORD, iterations=390_000)
        db.commit()
    assert security.needs_rehash(user().password_hash)
    assert login(client).status_code == 200
    assert user().password_hash.startswith(f"pbkdf2_sha256${security.ITERATIONS}$")
    assert not security.needs_rehash(user().password_hash) and security.ITERATIONS >= 600_000
    assert login(client).status_code == 200


# ---------- sessions ----------
def test_signing_out_ends_the_session_on_the_server(client):
    h = signed_in(client)
    assert client.get(f"{A}/me", headers=h).status_code == 200
    assert client.post(f"{A}/logout", headers=h).status_code == 204
    r = client.get(f"{A}/me", headers=h)                 # the same token, kept: no longer good
    assert r.status_code == 401 and r.headers["x-session-ended"] == "signed_out"
    assert "sign_out" in actions()


def test_a_session_ends_after_the_idle_timeout_but_background_requests_dont_keep_it_alive(client):
    h = signed_in(client)
    r = login(client)
    assert r.json()["idle_timeout"] == 30 * 60

    def age(minutes):
        with SessionLocal() as db:
            for s in db.scalars(select(AdminSession)):
                s.last_seen_at = now() - timedelta(minutes=minutes)
            db.commit()

    age(20)
    assert client.get(f"{A}/me", headers={**h, "X-Syntro-Background": "1"}).status_code == 200
    with SessionLocal() as db:                           # a timer's request doesn't count as use
        assert all(now() - s.last_seen_at > timedelta(minutes=19) for s in db.scalars(select(AdminSession)))
    assert client.get(f"{A}/me", headers=h).status_code == 200      # someone clicking does
    age(31)
    r = client.get(f"{A}/me", headers=h)
    assert r.status_code == 401 and r.headers["x-session-ended"] == "idle" and "without activity" in r.json()["detail"]
    assert client.get(f"{A}/me", headers=h).headers["x-session-ended"] == "idle"
    assert "session_idle" in actions()


def test_sessions_can_be_listed_and_ended_one_at_a_time(client):
    mine = signed_in(client)
    other = signed_in(client, device="browser-two-0123456789abcdef")
    rows = client.get(f"{A}/account/sessions", headers=mine).json()
    assert len(rows) == 2 and [r["current"] for r in rows].count(True) == 1
    theirs = next(r["id"] for r in rows if not r["current"])
    assert client.delete(f"{A}/account/sessions/{theirs}", headers=mine).status_code == 204
    assert client.get(f"{A}/me", headers=other).status_code == 401
    assert client.get(f"{A}/me", headers=mine).status_code == 200
    assert client.delete(f"{A}/account/sessions/{theirs}", headers=mine).status_code == 404
    assert "session_ended" in actions() and "deleted" not in actions()       # logged once, as what it is
    with SessionLocal() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "session_ended")).detail == "a browser"


def test_sign_out_everywhere_and_password_change_end_the_other_sessions(client):
    one, two = signed_in(client), signed_in(client)
    r = client.post(f"{A}/account/sign-out-everywhere", headers=one)
    assert r.status_code == 200
    fresh = auth(r.json()["access_token"])
    assert client.get(f"{A}/me", headers=two).status_code == 401
    assert client.get(f"{A}/me", headers=one).status_code == 401
    assert client.get(f"{A}/me", headers=fresh).status_code == 200
    three = signed_in(client)
    r = client.post(f"{A}/account/password", headers=fresh, json={"current": PASSWORD, "password": "a-brand-new-passphrase"})
    assert r.status_code == 200
    assert client.get(f"{A}/me", headers=three).status_code == 401
    assert client.get(f"{A}/me", headers=auth(r.json()["access_token"])).status_code == 200
    with SessionLocal() as db:
        reasons = sorted(s.end_reason or "open" for s in db.scalars(select(AdminSession)))
    assert reasons == ["ended_elsewhere", "ended_elsewhere", "open", "password_changed", "password_changed"]


def test_a_new_browser_gets_an_email_a_known_one_doesnt(client, notices):
    signed_in(client)
    signed_in(client)
    signed_in(client, device="browser-two-0123456789abcdef")
    signed_in(client, device=None)                     # no id at all: treated as new
    assert notices == ["New sign-in to your admin account"] * 3
    assert actions() == ["sign_in_new_device", "sign_in", "sign_in_new_device", "sign_in_new_device"]


def test_the_browser_is_remembered_across_the_two_factor_step(client, notices, monkeypatch):
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(tf.time, "time", lambda: clock["t"])
    h = signed_in(client)
    secret = client.post(f"{A}/account/2fa/setup", headers=h, json={"password": PASSWORD}).json()["secret"]
    client.post(f"{A}/account/2fa/enable", headers=h, json={"code": tf.code_at(secret, tf.current_step())})
    clock["t"] += tf.STEP
    notices.clear()
    mfa = login(client).json()["mfa_token"]
    assert client.post(f"{A}/login/2fa", json={"mfa_token": mfa, "code": "000000"}).status_code == 403
    r = client.post(f"{A}/login/2fa", json={"mfa_token": mfa, "code": tf.code_at(secret, tf.current_step())})
    assert r.status_code == 200 and notices == []      # same browser as before
    assert actions()[-2:] == ["code_failed", "sign_in"]


def test_too_many_wrong_codes_warn_once(client, notices, monkeypatch):
    monkeypatch.setattr(tf.time, "time", lambda: 1_800_000_000.0)
    h = signed_in(client)
    secret = client.post(f"{A}/account/2fa/setup", headers=h, json={"password": PASSWORD}).json()["secret"]
    r = client.post(f"{A}/account/2fa/enable", headers=h, json={"code": tf.code_at(secret, tf.current_step())})
    h = auth(r.json()["access_token"])
    notices.clear()
    mfa_limiter.reset()
    mfa = login(client).json()["mfa_token"]
    codes = [client.post(f"{A}/login/2fa", json={"mfa_token": mfa, "code": "000000"}).status_code for _ in range(10)]
    assert codes == [403] * 10
    for _ in range(3):
        assert client.post(f"{A}/account/2fa/disable", headers=h,
                           json={"password": PASSWORD, "code": "000000"}).status_code == 429
    assert notices == ["Too many wrong sign-in codes"] and actions().count("codes_blocked") == 1


# ---------- keys ----------
def test_each_job_has_its_own_key():
    derived = {keys.derive(p) for p in (keys.JWT, keys.TOTP, keys.FORM, keys.IP)}
    assert len(derived) == 4 and all(len(k) == 32 for k in derived)
    assert keys.derive(keys.JWT) != os.environ["SECRET_KEY"].encode()


def test_changing_secret_key_keeps_sessions_two_factor_and_forms_working(client, monkeypatch):
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(tf.time, "time", lambda: clock["t"])
    h = signed_in(client)
    secret = client.post(f"{A}/account/2fa/setup", headers=h, json={"password": PASSWORD}).json()["secret"]
    r = client.post(f"{A}/account/2fa/enable", headers=h, json={"code": tf.code_at(secret, tf.current_step())})
    h = auth(r.json()["access_token"])
    form = spam.issue_form_token()
    old_sealed = user().totp_secret

    new_key = "a-new-and-much-longer-secret-key-0123456789"
    with_settings(monkeypatch, secret_key=new_key, previous_secret_keys=["test-secret"])
    assert client.get(f"{A}/me", headers=h).status_code == 200           # signed with the old key, still good
    assert spam.check_form_token(form) is None
    assert not tf.is_current(old_sealed) and tf.unseal(old_sealed) == secret

    manage(["reseal"])
    assert tf.is_current(user().totp_secret) and tf.unseal(user().totp_secret) == secret

    with_settings(monkeypatch, secret_key=new_key, previous_secret_keys=[])      # the old key dropped
    assert client.get(f"{A}/me", headers=h).status_code == 401
    assert spam.check_form_token(form) == "invalid"
    assert tf.unseal(user().totp_secret) == secret


def test_a_secret_sealed_the_old_way_still_opens_and_moves_at_sign_in(client, monkeypatch):
    from cryptography.fernet import Fernet
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(tf.time, "time", lambda: clock["t"])
    secret = tf.new_secret()
    with SessionLocal() as db:
        u = db.scalar(select(AdminUser).where(AdminUser.email == EMAIL))
        u.totp_secret = Fernet(keys.legacy_fernet_key("test-secret")).encrypt(secret.encode()).decode()
        u.recovery_codes = []
        db.commit()
    assert not tf.is_current(user().totp_secret)
    mfa = login(client).json()["mfa_token"]
    r = client.post(f"{A}/login/2fa", json={"mfa_token": mfa, "code": tf.code_at(secret, tf.current_step())})
    assert r.status_code == 200 and tf.is_current(user().totp_secret)


def test_production_needs_a_long_random_secret_key():
    def start(key):
        env = {**os.environ, "APP_ENV": "production", "SECRET_KEY": key, "SYNTRO_ENV_FILE": os.devnull}
        return subprocess.run([sys.executable, "-c", "import app.config"], cwd=Path(__file__).parent.parent, env=env,
                              capture_output=True, text=True)
    assert "must be set" in start("dev-only-change-me").stderr
    assert "at least 32 random characters" in start("short-key").stderr
    assert "at least 32 random characters" in start("a" * 40).stderr
    assert start("vT4b9QmZr2LxW8kPj6NcY1sHd3FgE7uA0oKiBqRt").returncode == 0


# ---------- audit log ----------
def test_deletions_and_imports_are_logged_and_shown(client):
    h = signed_in(client)
    pid = client.post(f"{A}/portfolios", headers=h, json={"name": "Scratch", "base_currency": "CAD"}).json()["id"]
    r = client.post(f"{A}/portfolios/{pid}/import", headers=h, data={"options": "{}"},
                    files={"file": ("activity.csv", ACTIVITY.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    assert client.delete(f"{A}/portfolios/{pid}", headers=h).status_code == 204
    assert client.delete(f"{A}/portfolios/{pid}", headers=h).status_code == 404       # a failed one isn't
    login(client, "wrong-password-here")
    items = client.get(f"{A}/account/activity", headers=h).json()["items"]
    assert [i["action"] for i in items] == ["sign_in_failed", "deleted", "import", "sign_in_new_device"]
    assert items[1]["detail"] == f"portfolios/{pid}" and items[1]["label"] == "Deleted" and items[1]["thisSession"]
    assert items[2]["detail"] == "6 entries into Scratch from activity.csv"
    assert items[0]["place"] == items[3]["place"] and len(items[0]["place"]) == 6
    page = client.get(f"{A}/account/activity", headers=h, params={"limit": 2}).json()
    assert page["more"] and len(page["items"]) == 2
    rest = client.get(f"{A}/account/activity", headers=h, params={"before": page["items"][-1]["id"]}).json()
    assert [i["action"] for i in rest["items"]] == ["import", "sign_in_new_device"] and not rest["more"]


def test_browser_names_are_short():
    from app.audit import browser_name
    edge = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36 Edg/140.0"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    assert browser_name(edge) == "Edge on Windows" and browser_name(iphone) == "Safari on iOS"
    assert browser_name("") == "an unknown browser" and browser_name("curl/8.0") == "a browser"


def test_old_events_and_sessions_are_pruned(client):
    from app import audit
    signed_in(client)
    with SessionLocal() as db:
        db.add(AuditEvent(action="sign_in", at=now() - timedelta(days=400)))
        db.add(AdminSession(id="x" * 32, user_id=user().id, expires_at=now() - timedelta(days=40)))
        db.commit()
        assert audit.prune(db) == 1
        assert db.scalar(select(AdminSession).where(AdminSession.id == "x" * 32)) is None
        assert len(db.scalars(select(AuditEvent)).all()) == 1 and len(db.scalars(select(AdminSession)).all()) == 1


# ---------- headers and size limits ----------
def test_security_headers(client, monkeypatch):
    r = client.get("/api/health")
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert "camera=()" in r.headers["permissions-policy"]
    assert r.headers["cross-origin-opener-policy"] == "same-origin" and r.headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in r.headers
    with_settings(monkeypatch, env="production", trust_proxy=True)
    assert "strict-transport-security" not in client.get("/api/health").headers         # plain http: no HSTS
    r = client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")


def test_oversized_requests_are_refused(client):
    big = {"email": EMAIL, "password": "x" * (1024 * 1024 + 10)}
    assert client.post(f"{A}/login", json=big).status_code == 413
    h = signed_in(client)
    pid = client.post(f"{A}/portfolios", headers=h, json={"name": "Big", "base_currency": "CAD"}).json()["id"]
    two_mb = "Date,Action,Symbol,Quantity,Price,Currency\n" + "2026-01-05,Deposit,,,1,CAD\n" * 80_000
    assert len(two_mb) > 2 * 1024 * 1024
    r = client.post(f"{A}/portfolios/{pid}/import/preview", headers=h, data={"options": "{}"},
                    files={"file": ("big.csv", two_mb.encode(), "text/csv")})
    assert r.status_code != 413, r.text                # an import may be up to 5 MB


# ---------- two-factor required ----------
def test_required_two_factor_opens_only_account_until_it_is_on(client, notices, monkeypatch):
    with_settings(monkeypatch, require_2fa=True)
    monkeypatch.setattr(tf.time, "time", lambda: 1_800_000_000.0)
    r = login(client)
    assert r.json()["setup_2fa"] is True
    h = auth(r.json()["access_token"])
    blocked = client.get(f"{A}/inquiries", headers=h)
    assert blocked.status_code == 403 and blocked.headers["x-syntro-setup"] == "2fa"
    assert client.get(f"{A}/portfolios", headers=h).status_code == 403
    assert client.get(f"{A}/me", headers=h).status_code == 200
    acc = client.get(f"{A}/account", headers=h).json()
    assert acc["twoFactorRequired"] is True and acc["twoFactor"] is False
    secret = client.post(f"{A}/account/2fa/setup", headers=h, json={"password": PASSWORD}).json()["secret"]
    r = client.post(f"{A}/account/2fa/enable", headers=h, json={"code": tf.code_at(secret, tf.current_step())})
    assert r.status_code == 200 and "setup_2fa" not in r.json()
    h = auth(r.json()["access_token"])
    assert client.get(f"{A}/inquiries", headers=h).status_code == 200
    r = client.post(f"{A}/account/2fa/disable", headers=h,
                    json={"password": PASSWORD, "code": r.json()["recoveryCodes"][0]})
    assert r.status_code == 409 and user().totp_secret                  # required: it stays on


def test_two_factor_is_optional_unless_required(client):
    r = login(client)
    assert "setup_2fa" not in r.json()
    assert client.get(f"{A}/inquiries", headers=auth(r.json()["access_token"])).status_code == 200


# ---------- CSV exports ----------
def test_exported_cells_cannot_run_as_formulas(client):
    from app.utils import safe_cell
    for bad in ("=HYPERLINK(\"x\")", "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"):
        assert safe_cell(bad) == "'" + bad
    for fine in ("-12.50", "+3", "Hello", "", 42, None):
        assert safe_cell(fine) == fine
    h = signed_in(client)
    with SessionLocal() as db:
        from app.models import Inquiry
        db.add(Inquiry(full_name="=cmd|' /C calc'!A0", organization="Org", email="a@b.example", category="general",
                       subject="\t=1+1", message="Hi", consent_at=now()))
        db.commit()
    body = client.get(f"{A}/inquiries/export.csv", headers=h).text
    assert "'=cmd|" in body and "'\t=1+1" in body


# ---------- settings ----------
def test_settings_file_readable_by_others_is_flagged(tmp_path):
    from app.config import env_file_too_open
    f = tmp_path / ".env"
    f.write_text("SECRET_KEY=x\n")
    f.chmod(0o644)
    assert env_file_too_open(f) is (os.name == "posix")
    f.chmod(0o600)
    assert env_file_too_open(f) is False
    assert env_file_too_open(tmp_path / "missing") is False


def test_production_defaults_are_strict():
    env = {**os.environ, "APP_ENV": "production", "SECRET_KEY": "k" * 20 + "abcdefghijklmnop",
           "SYNTRO_ENV_FILE": "/nonexistent"}
    env.pop("AUTO_CREATE_TABLES", None)
    env.pop("REQUIRE_2FA", None)
    out = subprocess.run([sys.executable, "-c", "from app.config import settings as s; print(s.auto_create_tables, s.require_2fa)"],
                         env=env, capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent)
    assert out.stdout.split() == ["False", "True"], out.stderr


def test_only_one_set_of_api_docs(client):
    assert client.get("/redoc").status_code == 404
    assert client.get("/docs/oauth2-redirect").status_code == 404

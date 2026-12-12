"""Two-factor sign-in, recovery codes, password change and reset, signing out everywhere."""
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app import twofactor as tf  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.manage import main as manage  # noqa: E402
from app.models import AdminUser, PasswordReset  # noqa: E402
from app import signin  # noqa: E402
from app.routers import account  # noqa: E402
from app.spam import mfa_limiter, reset_limiter  # noqa: E402

EMAIL, PASSWORD = "admin@syntro.test", "correct-horse-battery"
A = "/api/admin"


@pytest.fixture(autouse=True)
def limits_and_clock(monkeypatch):
    mfa_limiter.reset()
    reset_limiter.reset()
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(tf.time, "time", lambda: clock["t"])
    return clock


def tick(clock, steps=1):
    clock["t"] += tf.STEP * steps


def code(secret):
    return tf.code_at(secret, tf.current_step())


@pytest.fixture
def mail(monkeypatch):
    sent = []
    monkeypatch.setattr(account, "digest_configured", lambda: True)
    monkeypatch.setattr(account, "send_password_reset", lambda to, link, minutes: sent.append(("reset", to, link)) or True)
    monkeypatch.setattr(signin, "send_security_notice",
                        lambda to, what, detail="": sent.append(("notice", to, what)) or True)
    return sent


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_totp_matches_the_rfc_and_refuses_replays():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"             # RFC 6238's SHA-1 key, "12345678901234567890"
    assert tf.code_at(secret, 59 // 30) == "287082" and tf.code_at(secret, 1111111109 // 30) == "081804"
    step = tf.verify(secret, "287 082", now=59)
    assert step == 1 and tf.verify(secret, "287082", last_step=step, now=59) is None
    assert tf.verify(secret, "287082", now=59 + 5) == 1                  # the next step: one step of drift is fine
    assert tf.verify(secret, "287082", now=59 + 95) is None and tf.verify(secret, "12345", now=59) is None
    assert tf.unseal(tf.seal(secret)) == secret and tf.unseal("garbage") is None
    codes = tf.new_recovery_codes()
    assert len(set(codes)) == 10 and all(tf.looks_like_recovery(c) for c in codes)
    hashes = [tf.hash_code(c) for c in codes]
    left = tf.use_recovery(hashes, codes[3].upper())
    assert len(left) == 9 and tf.use_recovery(left, codes[3]) is None
    assert "secret=" in tf.otpauth_uri(secret, EMAIL) and tf.qr_svg("otpauth://x").startswith("<svg")


def test_two_factor_setup_sign_in_and_turn_off(client, mail, limits_and_clock):
    clock = limits_and_clock
    h = admin_headers(client)
    assert client.get(f"{A}/account", headers=h).json()["twoFactor"] is False
    assert client.post(f"{A}/account/2fa/setup", json={"password": "wrong"}, headers=h).status_code == 403
    s = client.post(f"{A}/account/2fa/setup", json={"password": PASSWORD}, headers=h).json()
    secret = s["secret"]
    assert s["qrSvg"].startswith("<svg") and "SYNTRO" in s["uri"]
    with SessionLocal() as db:
        assert secret not in (db.query(AdminUser).one().totp_pending or "")           # encrypted at rest
    assert client.post(f"{A}/account/2fa/enable", json={"code": "000000"}, headers=h).status_code == 403
    on = client.post(f"{A}/account/2fa/enable", json={"code": code(secret)}, headers=h)
    assert on.status_code == 200, on.text
    on = on.json()
    rcodes = on["recoveryCodes"]
    assert len(rcodes) == 10 and on["account"]["twoFactor"] and on["account"]["recoveryCodesLeft"] == 10
    assert client.get(f"{A}/account", headers=h).status_code == 401                   # other sessions ended
    h = auth(on["access_token"])
    assert ("notice", EMAIL, "Two-factor sign-in was turned on") in mail

    # sign in: password, then a code
    r = client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).json()
    assert r == {"mfa_required": True, "mfa_token": r["mfa_token"]}
    assert client.get(f"{A}/account", headers=auth(r["mfa_token"])).status_code == 401   # not a session
    assert client.post(f"{A}/login/2fa", json={"mfa_token": r["mfa_token"], "code": code(secret)}).status_code == 403  # used
    tick(clock)
    ok = client.post(f"{A}/login/2fa", json={"mfa_token": r["mfa_token"], "code": code(secret)})
    assert ok.status_code == 200 and ok.json()["access_token"]
    assert client.post(f"{A}/login/2fa", json={"mfa_token": "nope", "code": "123456"}).status_code == 401
    # a recovery code works once
    r2 = client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).json()
    rc = client.post(f"{A}/login/2fa", json={"mfa_token": r2["mfa_token"], "code": rcodes[0]}).json()
    assert rc["usedRecoveryCode"] and rc["recoveryCodesLeft"] == 9
    assert client.post(f"{A}/login/2fa", json={"mfa_token": r2["mfa_token"], "code": rcodes[0]}).status_code == 403
    # a fresh set of recovery codes replaces the old ones
    tick(clock, 11)
    h = auth(ok.json()["access_token"])
    new = client.post(f"{A}/account/2fa/recovery-codes", json={"password": PASSWORD, "code": code(secret)}, headers=h).json()
    assert len(new["recoveryCodes"]) == 10 and new["recoveryCodes"][0] != rcodes[1]

    # turning it off needs the password and a code
    tick(clock)
    assert client.post(f"{A}/account/2fa/disable", json={"password": PASSWORD, "code": "111111"}, headers=h).status_code == 403
    off = client.post(f"{A}/account/2fa/disable", json={"password": PASSWORD, "code": new["recoveryCodes"][0]}, headers=h)
    assert off.status_code == 200 and off.json()["twoFactor"] is False
    assert "access_token" in client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).json()


def test_codes_are_rate_limited(client, mail):
    h = admin_headers(client)
    secret = client.post(f"{A}/account/2fa/setup", json={"password": PASSWORD}, headers=h).json()["secret"]
    client.post(f"{A}/account/2fa/enable", json={"code": code(secret)}, headers=h)
    mfa = client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).json()["mfa_token"]
    codes = [client.post(f"{A}/login/2fa", json={"mfa_token": mfa, "code": "000000"}).status_code for _ in range(11)]
    assert codes[:9] == [403] * 9 and codes[-1] == 429


def test_change_password_and_sign_out_everywhere(client, mail):
    h = admin_headers(client)
    other = admin_headers(client)
    bad = client.post(f"{A}/account/password", json={"current": PASSWORD, "password": "short"}, headers=h)
    assert bad.status_code == 422 and "12" in bad.json()["detail"]
    assert client.post(f"{A}/account/password", json={"current": "nope", "password": "a-much-better-one-42"},
                       headers=h).status_code == 403
    r = client.post(f"{A}/account/password", json={"current": PASSWORD, "password": "a-much-better-one-42"}, headers=h)
    assert r.status_code == 200
    h = auth(r.json()["access_token"])
    assert client.get(f"{A}/account", headers=h).status_code == 200
    assert client.get(f"{A}/account", headers=other).status_code == 401
    assert client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 401
    out = client.post(f"{A}/account/sign-out-everywhere", headers=h).json()
    assert client.get(f"{A}/account", headers=h).status_code == 401
    assert client.get(f"{A}/account", headers=auth(out["access_token"])).status_code == 200
    assert ("notice", EMAIL, "Your password was changed") in mail


def test_password_reset_by_email(client, mail, limits_and_clock):
    other = admin_headers(client)
    for email in (EMAIL, "nobody@syntro.test"):                  # the same answer either way
        r = client.post(f"{A}/password/forgot", json={"email": email})
        assert r.status_code == 202 and "reset link" in r.json()["message"]
    (kind, to, link), = [m for m in mail if m[0] == "reset"]
    token = link.split("token=")[1]
    assert to == EMAIL and link.startswith("http://localhost:4200/admin/reset-password?token=")
    with SessionLocal() as db:
        assert token not in db.query(PasswordReset).one().token_hash                  # only the hash is kept
    assert client.get(f"{A}/password/reset", params={"token": token}).json() == {"valid": True, "needsCode": False, "minPassword": 12}
    assert client.post(f"{A}/password/reset", json={"token": token, "password": "short"}).status_code == 422
    ok = client.post(f"{A}/password/reset", json={"token": token, "password": "brand-new-password-7"})
    assert ok.status_code == 200
    assert client.post(f"{A}/password/reset", json={"token": token, "password": "brand-new-password-8"}).status_code == 400
    assert client.get(f"{A}/password/reset", params={"token": token}).json()["valid"] is False
    assert client.get(f"{A}/account", headers=other).status_code == 401              # old sessions ended
    assert "access_token" in client.post(f"{A}/login", json={"email": EMAIL, "password": "brand-new-password-7"}).json()
    assert ("notice", EMAIL, "Your password was reset") in mail

    # with two-factor on, the link alone isn't enough
    h = admin_headers_with(client, "brand-new-password-7")
    secret = client.post(f"{A}/account/2fa/setup", json={"password": "brand-new-password-7"}, headers=h).json()["secret"]
    client.post(f"{A}/account/2fa/enable", json={"code": code(secret)}, headers=h)
    client.post(f"{A}/password/forgot", json={"email": EMAIL})
    token = [m for m in mail if m[0] == "reset"][-1][2].split("token=")[1]
    assert client.get(f"{A}/password/reset", params={"token": token}).json()["needsCode"] is True
    assert client.post(f"{A}/password/reset", json={"token": token, "password": "third-password-here"}).status_code == 403
    tick(limits_and_clock)
    assert client.post(f"{A}/password/reset", json={"token": token, "password": "third-password-here",
                                                     "code": code(secret)}).status_code == 200
    # expired links don't work
    client.post(f"{A}/password/forgot", json={"email": EMAIL})
    token = [m for m in mail if m[0] == "reset"][-1][2].split("token=")[1]
    with SessionLocal() as db:
        row = db.query(PasswordReset).filter(PasswordReset.used_at.is_(None)).one()
        row.expires_at = row.created_at
        db.commit()
    assert client.get(f"{A}/password/reset", params={"token": token}).json()["valid"] is False


def admin_headers_with(client, password):
    r = client.post(f"{A}/login", json={"email": EMAIL, "password": password})
    assert r.status_code == 200, r.text
    return auth(r.json()["access_token"])


def test_forgot_without_email_says_how_to_reset_locally(client):
    r = client.post(f"{A}/password/forgot", json={"email": EMAIL})
    assert r.status_code == 503 and "python -m app.manage reset-password" in r.json()["detail"]


def test_manage_command_resets_and_turns_off_two_factor(client, mail, monkeypatch, capsys):
    h = admin_headers(client)
    secret = client.post(f"{A}/account/2fa/setup", json={"password": PASSWORD}, headers=h).json()["secret"]
    client.post(f"{A}/account/2fa/enable", json={"code": code(secret)}, headers=h)
    manage(["disable-2fa"])
    assert "access_token" in client.post(f"{A}/login", json={"email": EMAIL, "password": PASSWORD}).json()
    answers = iter(["fresh-password-from-cli", "fresh-password-from-cli"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    manage(["reset-password", EMAIL])
    assert "Password changed" in capsys.readouterr().out
    assert client.post(f"{A}/login", json={"email": EMAIL, "password": "fresh-password-from-cli"}).status_code == 200
    with pytest.raises(SystemExit):
        manage(["sign-out-everywhere", "missing@syntro.test"])

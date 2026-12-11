import os

os.environ.update({
    "DATABASE_URL": "sqlite://",
    "MIN_FORM_SECONDS": "0",
    "SECRET_KEY": "test-secret",
    "ADMIN_EMAIL": "admin@syntro.test",
    "ADMIN_PASSWORD": "correct-horse-battery",
    "CONTACT_RATE_LIMIT_PER_HOUR": "3",
    "AUTO_CREATE_TABLES": "true",
    "APP_ENV": "development",
    "SCHEDULER_ENABLED": "false",   # tests run checks by hand
    "SYNTRO_ENV_FILE": os.devnull,  # never pick up a developer's backend/.env during tests
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import run as seed  # noqa: E402
from app.spam import contact_limiter, login_limiter  # noqa: E402

VALID = {
    "full_name": "Jane Doe", "organization": "Example Pension Fund", "email": "jane@examplepension.org",
    "category": "Institutional inquiry", "subject": "Introductory call",
    "message": "We would like to learn more about your approach to oversight.", "consent": True,
}


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    seed(samples=True, publish=True)
    contact_limiter.reset()
    login_limiter.reset()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def token(client):
    return client.get("/api/contact/token").json()["token"]


def admin_headers(client):
    r = client.post("/api/admin/login", json={"email": "admin@syntro.test", "password": "correct-horse-battery"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_articles_search_filter_and_detail(client):
    r = client.get("/api/articles").json()
    assert r["total"] == 6
    r = client.get("/api/articles", params={"category": "risk-management"}).json()
    assert [a["slug"] for a in r["items"]] == ["designing-limits-before-ideas"]
    r = client.get("/api/articles", params={"q": "overfitting"}).json()
    assert r["total"] == 1
    d = client.get("/api/articles/why-human-review-still-matters").json()
    assert d["body"] and len(d["related"]) == 3
    assert client.get("/api/articles/missing").status_code == 404


def test_leaders_hidden_until_published(client):
    h = admin_headers(client)
    r = client.post("/api/admin/leaders", headers=h, json={"name": "A Person", "role": "Chief Investment Officer"})
    assert r.status_code == 201
    assert client.get("/api/leaders").json() == []
    client.put(f"/api/admin/leaders/{r.json()['id']}", headers=h,
               json={"name": "A Person", "role": "Chief Investment Officer", "published": True})
    assert len(client.get("/api/leaders").json()) == 1


def test_contact_success_and_admin_management(client):
    r = client.post("/api/contact", json={**VALID, "form_token": token(client)})
    assert r.status_code == 201, r.text
    h = admin_headers(client)
    items = client.get("/api/admin/inquiries", headers=h).json()["items"]
    assert len(items) == 1 and items[0]["status"] == "new"
    iid = items[0]["id"]
    r = client.patch(f"/api/admin/inquiries/{iid}", headers=h, json={"status": "in_review", "notes": "Call Tuesday"})
    assert r.json()["status"] == "in_review"
    assert client.delete(f"/api/admin/inquiries/{iid}", headers=h).status_code == 204


@pytest.mark.parametrize("field,value", [
    ("email", "jane@gmail.com"), ("email", "not-an-email"), ("consent", False),
    ("message", "too short"), ("full_name", "Jane\nBcc: x@y.z"), ("category", "Other"),
])
def test_contact_validation(client, field, value):
    r = client.post("/api/contact", json={**VALID, field: value, "form_token": token(client)})
    assert r.status_code == 422


def test_contact_spam_protection(client):
    # honeypot: looks successful, nothing stored
    r = client.post("/api/contact", json={**VALID, "website": "http://spam", "form_token": token(client)})
    assert r.status_code == 201
    assert client.get("/api/admin/inquiries", headers=admin_headers(client)).json()["total"] == 0
    # forged token
    assert client.post("/api/contact", json={**VALID, "form_token": "123.bad-signature"}).status_code == 400


def test_contact_rate_limit(client):
    codes = [client.post("/api/contact", json={**VALID, "form_token": token(client)}).status_code for _ in range(4)]
    assert codes[-1] == 429


def test_admin_requires_auth(client):
    assert client.get("/api/admin/inquiries").status_code == 401
    assert client.get("/api/admin/inquiries", headers={"Authorization": "Bearer junk"}).status_code == 401
    r = client.post("/api/admin/login", json={"email": "admin@syntro.test", "password": "wrong"})
    assert r.status_code == 401


def test_cms_article_lifecycle(client):
    h = admin_headers(client)
    cat = client.get("/api/categories").json()[0]["id"]
    body = {"title": "A new research note", "excerpt": "A short summary of the note.",
            "body": "First paragraph of the note.\n\nSecond paragraph.", "category_id": cat,
            "author_name": "SYNTRO Research Team"}
    a = client.post("/api/admin/articles", headers=h, json=body).json()
    assert a["slug"] == "a-new-research-note" and a["published"] is False
    assert client.get("/api/articles/a-new-research-note").status_code == 404
    client.put(f"/api/admin/articles/{a['id']}", headers=h, json={**body, "published": True})
    assert client.get("/api/articles/a-new-research-note").status_code == 200


def test_settings_placeholders(client):
    s = client.get("/api/settings").json()
    assert s["office_address"] is None
    h = admin_headers(client)
    client.put("/api/admin/settings", headers=h, json={"values": {"phone": "+1 555 0100"}})
    assert client.get("/api/settings").json()["phone"] == "+1 555 0100"
    assert client.put("/api/admin/settings", headers=h, json={"values": {"evil": "x"}}).status_code == 422

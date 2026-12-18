import json
import time

from fastapi.testclient import TestClient

from app.auth import _b64, _session_token, _sign, _verify
from app.main import app
from app.settings import settings

client = TestClient(app)


def test_login_and_me(monkeypatch):
    monkeypatch.setattr(settings, "admin_password", "correct-test-password")
    monkeypatch.setattr(settings, "admin_username", "admin")
    response = client.post("/api/v1/auth/login", json={"username": "admin", "password": "correct-test-password"})
    assert response.status_code == 200
    assert response.json()["authenticated"] is True
    assert "ca_session" in response.cookies
    assert "ca_csrf" in response.cookies
    me_response = client.get("/api/v1/auth/me", cookies=response.cookies)
    assert me_response.status_code == 200
    assert me_response.json()["username"] == "admin"


def test_invalid_credentials(monkeypatch):
    monkeypatch.setattr(settings, "admin_password", "correct-test-password")
    response = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"})
    assert response.status_code == 401


def test_logout_requires_csrf(monkeypatch):
    monkeypatch.setattr(settings, "admin_password", "correct-test-password")
    login_response = client.post("/api/v1/auth/login", json={"username": "admin", "password": "correct-test-password"})
    response = client.post("/api/v1/auth/logout", cookies=login_response.cookies)
    assert response.status_code == 403


def test_logout_revokes_session(monkeypatch):
    monkeypatch.setattr(settings, "admin_password", "correct-test-password")
    login_response = client.post("/api/v1/auth/login", json={"username": "admin", "password": "correct-test-password"})
    csrf = login_response.json()["csrf_token"]
    logout_response = client.post(
        "/api/v1/auth/logout",
        cookies=login_response.cookies,
        headers={"X-CSRF-Token": csrf},
    )
    assert logout_response.status_code == 200
    me_response = client.get("/api/v1/auth/me", cookies=login_response.cookies)
    assert me_response.status_code == 401


def test_logout_does_not_claim_success_when_revocation_write_fails(monkeypatch):
    from app import auth

    monkeypatch.setattr(settings, "admin_password", "correct-test-password")
    login_response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "correct-test-password"},
    )
    csrf = login_response.json()["csrf_token"]
    monkeypatch.setattr(auth, "persist_revocation", lambda *_args: False)

    logout_response = client.post(
        "/api/v1/auth/logout",
        cookies=login_response.cookies,
        headers={"X-CSRF-Token": csrf},
    )

    assert logout_response.status_code == 503
    assert logout_response.json()["detail"] == (
        "Session revocation is unavailable; logout was not completed"
    )
    # The cookie remains usable, allowing a retry instead of a false logout success.
    assert client.get("/api/v1/auth/me", cookies=login_response.cookies).status_code == 200


def test_signed_session_validates():
    assert _verify(_session_token("admin"))["sub"] == "admin"


def test_session_rejects_bad_signature():
    assert _verify("not-a-valid-token") is None


def test_session_rejects_future_issued_at():
    payload = _b64(
        json.dumps(
            {"sub": "admin", "iat": int(time.time()) + 3600, "sid": "future-session"}
        ).encode()
    )
    assert _verify(_sign(payload)) is None


def test_session_rejects_missing_session_id():
    payload = _b64(
        json.dumps({"sub": "admin", "iat": int(time.time())}).encode()
    )
    assert _verify(_sign(payload)) is None


def test_session_rejects_oversized_token():
    assert _verify("x" * 5000) is None

def test_atlas_token_cannot_access_admin_me_endpoint(monkeypatch):
    token = "atlas-test-token-" + ("x" * 48)
    monkeypatch.setattr(settings, "atlas_readonly_token", token)

    response = TestClient(app).get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


# --- Durable session revocation (survives simulated restart) ---

import sqlite3

from app import auth
from app.settings import settings as _settings


def _login_token(monkeypatch):
    # Mint the session directly: the login rate limiter (5/min/IP) is shared across tests.
    monkeypatch.setattr(_settings, "admin_username", "admin")
    return auth._session_token("admin"), "test-csrf-token-0123456789"


def test_revoked_session_stays_revoked_after_simulated_restart(monkeypatch):
    token, csrf = _login_token(monkeypatch)
    assert auth._verify(token) is not None

    c = TestClient(app)
    c.cookies.set("ca_session", token)
    c.cookies.set("ca_csrf", csrf)
    assert c.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert auth._verify(token) is None

    # Simulate a process restart: in-memory state is lost, durable store remains.
    auth._revoked_sessions.clear()
    assert auth._verify(token) is None

    after_restart = TestClient(app)
    after_restart.cookies.set("ca_session", token)
    assert after_restart.get("/api/v1/auth/me").status_code == 401


def test_unrevoked_session_still_valid_after_simulated_restart(monkeypatch):
    token, _ = _login_token(monkeypatch)
    auth._revoked_sessions.clear()
    assert auth._verify(token) is not None


def test_revocation_store_does_not_contain_raw_session_id_or_token(monkeypatch):
    token, _ = _login_token(monkeypatch)
    sid = auth._verify(token)["sid"]
    auth.revoke_session(token)
    with sqlite3.connect(_settings.session_revocation_path) as db:
        rows = db.execute("SELECT sid_hash, expires_at FROM revoked_sessions").fetchall()
    assert len(rows) == 1
    assert sid not in rows[0][0] and token not in rows[0][0]
    assert rows[0][1] > int(time.time())


def test_expired_revocation_entries_are_pruned(monkeypatch):
    from app import session_revocation

    token, _ = _login_token(monkeypatch)
    old_sid = auth._verify(token)["sid"]
    assert session_revocation.persist_revocation(old_sid, int(time.time()) - 10 * 86400)
    # A later revocation triggers pruning of the long-expired row.
    assert session_revocation.persist_revocation("another-sid", int(time.time()))
    with sqlite3.connect(_settings.session_revocation_path) as db:
        assert db.execute("SELECT COUNT(*) FROM revoked_sessions").fetchone()[0] == 1


def test_session_ttl_still_enforced_with_persistent_store(monkeypatch):
    payload = _b64(
        json.dumps(
            {"sub": "admin", "iat": int(time.time()) - _settings.session_ttl_seconds - 5, "sid": "old-session"}
        ).encode()
    )
    monkeypatch.setattr(_settings, "admin_username", "admin")
    assert _verify(_sign(payload)) is None


def test_unreadable_revocation_store_fails_closed(monkeypatch, tmp_path):
    token, _ = _login_token(monkeypatch)
    assert auth._verify(token) is not None
    # Point the store at a directory: sqlite cannot open it -> must reject, not accept.
    monkeypatch.setattr(_settings, "session_revocation_path", str(tmp_path))
    assert auth._verify(token) is None

from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.admin import set_password
from app.auth.security import HASHER, LIMIT, digest
from app.models.entities import WebSession, now
from conftest import ORIGIN, login


def test_login_and_cookie(client, migrated):
    assert login(client, password="incorrecta").status_code == 401
    assert login(client, username="desconocido").status_code == 401
    result = login(client, username=" ADMIN ")
    assert result.status_code == 200
    cookie = result.headers["set-cookie"].lower()
    assert all(part in cookie for part in ("__host-session=", "secure", "httponly", "samesite=lax", "path=/"))
    assert "domain=" not in cookie
    with Session(migrated) as db:
        assert db.get(WebSession, digest(client.cookies["__Host-session"])) is not None
    info = client.get("/auth/session")
    assert info.json() == result.json()
    assert info.headers["cache-control"] == "no-store"


def test_private_routes(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/recurrences").status_code == 401
    assert client.get("/auth/session").status_code == 401


def test_csrf(client, write_headers):
    path = "/api/projects"
    payload = {"name": "Privado"}
    assert login(client, origin="https://otro.test").status_code == 403
    assert client.post(path, json=payload, headers={"Origin": ORIGIN}).status_code == 403
    assert client.post(path, json=payload, headers={**write_headers, "Origin": "https://otro.test"}).status_code == 403
    assert client.post(path, json=payload, headers={**write_headers, "X-CSRF-Token": "incorrecto"}).status_code == 403
    assert client.post(path, json=payload, headers=write_headers).status_code == 201


def test_expired_session(client, migrated, write_headers):
    with Session(migrated) as db, db.begin():
        db.execute(update(WebSession).values(expires_at=now() - timedelta(seconds=1)))
    assert client.get("/api/projects").status_code == 401


def test_logout_revokes_session(client, write_headers):
    token = client.cookies["__Host-session"]
    assert client.post("/auth/logout", headers=write_headers).status_code == 204
    client.cookies.set("__Host-session", token)
    assert client.get("/auth/session").status_code == 401


def test_reset_revokes_sessions(client, migrated, write_headers):
    password = "nueva-credencial-de-prueba"
    with Session(migrated) as db, db.begin():
        set_password(db, "reset", "admin", HASHER.hash(password))
    assert client.get("/auth/session").status_code == 401
    assert login(client).status_code == 401
    assert login(client, password=password).status_code == 200


def test_login_limit(client, monkeypatch):
    monkeypatch.setattr("app.auth.security.time", lambda: 901)
    for _ in range(LIMIT):
        assert login(client, password="incorrecta").status_code == 401
    denied = login(client)
    assert denied.status_code == 429
    assert int(denied.headers["retry-after"]) > 0
    monkeypatch.setattr("app.auth.security.time", lambda: 1801)
    assert login(client).status_code == 200

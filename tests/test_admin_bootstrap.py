from concurrent.futures import ThreadPoolExecutor
import logging
import secrets
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.bootstrap import bootstrap_admin
from app.auth.security import HASHER
from app.core.config import Settings
from app.main import create_app
from app.models.entities import Admin
from conftest import ORIGIN, PASSWORD, login


@pytest.fixture
def empty(migrated):
    with Session(migrated) as db, db.begin():
        db.execute(delete(Admin))
    return migrated


@pytest.fixture
def password():
    return secrets.token_urlsafe(24)


def config(empty, **options):
    return Settings(app_env="test", database_url=empty.url.render_as_string(hide_password=False),
                    public_origin=ORIGIN, _env_file=None, **options)


def count(engine):
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(Admin))


@pytest.mark.parametrize("toggle", [None, "false", "yes", "1", "on"])
def test_activation_requires_explicit_true(empty, password, toggle, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    if toggle is None:
        monkeypatch.delenv("ADMIN_BOOTSTRAP_ENABLED", raising=False)
    else:
        monkeypatch.setenv("ADMIN_BOOTSTRAP_ENABLED", toggle)
    assert bootstrap_admin(empty, config(empty)) is False
    assert count(empty) == 0


def test_startup_creates_account_with_argon2id(empty, password, monkeypatch):
    monkeypatch.setenv("ADMIN_BOOTSTRAP_ENABLED", "true")
    monkeypatch.setenv("ADMIN_USERNAME", " Administrador ")
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    settings = config(empty)
    assert password not in repr(settings) and "admin_password" not in settings.model_dump_json()
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        assert login(client, username="administrador", password=password).status_code == 200
    with Session(empty) as db:
        admin = db.get(Admin, 1)
        assert admin.password_hash.startswith("$argon2id$")
        assert HASHER.verify(admin.password_hash, password)
        assert admin.password_hash != password


def test_existing_account_is_never_changed(migrated, password):
    with Session(migrated) as db:
        existing_hash = db.get(Admin, 1).password_hash
    changed = config(migrated, admin_bootstrap_enabled=True, admin_username="otro",
                     admin_password=password)
    assert bootstrap_admin(migrated, changed) is False
    assert bootstrap_admin(migrated, changed) is False
    with Session(migrated) as db:
        assert db.get(Admin, 1).username == "admin"
        assert db.get(Admin, 1).password_hash == existing_hash
        assert HASHER.verify(existing_hash, PASSWORD)
        assert count(migrated) == 1


def test_failed_flush_rolls_back_without_exposing_password(empty, password, caplog):
    settings = config(empty, admin_bootstrap_enabled=True, admin_password=password)

    def fail(db, _):
        if any(isinstance(obj, Admin) for obj in db.new):
            raise SQLAlchemyError(password)

    event.listen(Session, "after_flush", fail)
    try:
        with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
            with TestClient(create_app(settings), base_url=ORIGIN) as client:
                response = client.get("/health")
                assert response.status_code == 200 and password not in response.text
        assert "No se pudo completar el bootstrap" in caplog.text
        assert password not in caplog.text
        assert count(empty) == 0
    finally:
        event.remove(Session, "after_flush", fail)
    assert bootstrap_admin(empty, settings) is True


def test_incomplete_secret_does_not_create_account(empty, caplog):
    settings = config(empty, admin_bootstrap_enabled=True, admin_password="corta")
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        assert client.get("/ready").status_code == 200
    assert count(empty) == 0 and "corta" not in caplog.text


def test_concurrent_bootstrap_creates_once(empty, password):
    if empty.dialect.name != "postgresql":
        pytest.skip("Verifica el bloqueo transaccional PostgreSQL")
    settings = config(empty, admin_bootstrap_enabled=True, admin_password=password)
    barrier = Barrier(2)

    def start(_):
        barrier.wait(timeout=5)
        return bootstrap_admin(empty, settings)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(start, range(2))) == [False, True]
    assert count(empty) == 1


def test_public_activation_routes_are_gone(client):
    assert client.get("/configurar-cuenta").status_code == 404
    assert client.post("/configurar-cuenta").status_code == 404
    assert client.post("/configurar-cuenta/activar").status_code == 404

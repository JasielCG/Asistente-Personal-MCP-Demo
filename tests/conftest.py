import os

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.auth.security import HASHER
from app.core.config import Settings
from app.db.session import database_engine
from app.main import create_app
from app.models.entities import Admin

ORIGIN = "https://asistente.test"
PASSWORD = "credencial-solo-para-pruebas"


@pytest.fixture(scope="session")
def password_hash():
    return HASHER.hash(PASSWORD)


@pytest.fixture
def settings(tmp_path):
    # TEST_DATABASE_URL must point to an empty, disposable database dedicated to this run.
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'asistente.sqlite'}"
    return Settings(app_env="test", public_origin=ORIGIN, database_url=url, _env_file=None)


@pytest.fixture
def migrated(settings, password_hash):
    engine = database_engine(settings.database_url)
    cfg = Config("alembic.ini")
    with engine.begin() as conn:
        if inspect(conn).get_table_names():
            pytest.fail("Las pruebas requieren una base desechable vacía")
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    with Session(engine) as db, db.begin():
        db.add(Admin(username="admin", password_hash=password_hash))
    try:
        yield engine
    finally:
        if engine.dialect.name == "postgresql":
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                conn.execute(text("TRUNCATE tasks CASCADE"))
                command.downgrade(cfg, "base")
                conn.execute(text("DROP TABLE alembic_version"))
        engine.dispose()


@pytest.fixture
def client(settings, migrated):
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        yield client


def login(client, password=PASSWORD, username="admin", origin=ORIGIN):
    return client.post("/auth/login", json={"username": username, "password": password},
                       headers={"Origin": origin})


@pytest.fixture
def write_headers(client):
    response = login(client)
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}


@pytest.fixture
def project(client, write_headers):
    response = client.post("/api/projects", json={"name": "Personal"}, headers=write_headers)
    assert response.status_code == 201, response.text
    return "/api/projects/" + response.json()["id"]


@pytest.fixture
def task(client, write_headers, project):
    response = client.post(project + "/tasks", json={"title": "Revisar entregable"},
                           headers=write_headers)
    assert response.status_code == 201, response.text
    return project + "/tasks/" + response.json()["id"]

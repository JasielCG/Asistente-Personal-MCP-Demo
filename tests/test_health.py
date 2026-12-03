from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.main import create_app


def test_process_can_start_without_database():
    settings = Settings(app_env="test", database_url=None, _env_file=None)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503
        assert client.get("/").status_code == 200
        assert client.get("/static/portal.js").status_code == 200


def test_ready_requires_expected_revision(client, migrated):
    assert client.get("/ready").json() == {"status": "ready"}
    with migrated.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'otra'"))
    try:
        assert client.get("/ready").status_code == 503
    finally:
        with migrated.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = '0004_admin_activation'"))


def test_production_hides_documentation(client):
    settings = client.app.state.settings
    production = Settings(app_env="production", public_origin=settings.public_origin,
                          database_url="postgresql://127.0.0.1:1/unavailable", _env_file=None)
    with TestClient(create_app(production), base_url=settings.public_origin) as web:
        assert web.get("/docs").status_code == 404
        assert web.get("/openapi.json").status_code == 404
        assert web.get("/health").status_code == 200
        assert web.get("/ready").status_code == 503

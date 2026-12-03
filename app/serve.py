from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import database_engine
from app.main import create_app


ROOT = Path(__file__).resolve().parents[1]


def prepare_database(database_url):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    engine = database_engine(database_url)
    try:
        with engine.begin() as connection:
            # Serialize concurrent starts on the same PostgreSQL database.
            connection.execute(text("SELECT pg_advisory_xact_lock(1827594261)"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    finally:
        engine.dispose()


def main():
    try:
        settings = Settings()
    except (ValidationError, ValueError, KeyError):
        raise SystemExit("Configuración inválida. Revisa las variables del servicio.") from None
    if settings.database_url:
        try:
            prepare_database(settings.database_url)
        except (SQLAlchemyError, CommandError):
            raise SystemExit("No se pudo preparar PostgreSQL; verifica la conexión y el esquema.") from None
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port,
                access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()

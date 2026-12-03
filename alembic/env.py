from alembic import context
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import Base, database_engine
from app.models import entities, oauth, setup  # Register model metadata.


def migrate():
    supplied_connection = context.config.attributes.get("connection")
    url = None
    if supplied_connection is None:
        try:
            url = Settings().database_url
        except (ValueError, KeyError):
            raise SystemExit("Configuración inválida") from None
        if not url:
            raise SystemExit("Configura DATABASE_URL")
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    def run(connection):
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

    if supplied_connection is not None:
        run(supplied_connection)
        return
    engine = database_engine(url)
    try:
        with engine.connect() as connection:
            run(connection)
    except SQLAlchemyError:
        raise SystemExit("Falló la migración. Verifica la conexión y el estado del esquema.") from None
    finally:
        engine.dispose()


migrate()

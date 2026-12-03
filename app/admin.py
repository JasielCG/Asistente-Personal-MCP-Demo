import argparse
import getpass
import sys
import warnings

from sqlalchemy import delete, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.security import HASHER
from app.auth.bootstrap import USERNAME, lock_admin_creation
from app.core.config import Settings
from app.db.session import database_engine
from app.models.entities import Admin, Project, WebSession
from app.models.oauth import OAuthCode, OAuthGrant

PROJECTS = ("Trabajo", "Estudio", "Proyectos", "Casa", "Personal")


def set_password(db, action, username, password_hash):
    if action == "create":
        lock_admin_creation(db)
    admin = db.scalar(select(Admin).where(Admin.id == 1).with_for_update())
    if action == "create":
        if admin:
            raise ValueError("Ya existe una cuenta administradora")
        db.add(Admin(id=1, username=username, password_hash=password_hash))
    else:
        if admin is None or admin.username != username:
            raise ValueError("Cuenta administradora inexistente")
        admin.password_hash = password_hash
        db.execute(delete(WebSession).where(WebSession.admin_id == admin.id))
        db.execute(delete(OAuthCode).where(OAuthCode.admin_id == admin.id))
        db.execute(delete(OAuthGrant).where(OAuthGrant.admin_id == admin.id))


def init_projects(db):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(1274541962)"))
    roots = {row.name: row for row in db.scalars(select(Project).where(Project.parent_id.is_(None)))}
    for name in PROJECTS:
        if name not in roots:
            roots[name] = Project(name=name)
            db.add(roots[name])
    db.flush()
    parent = roots["Casa"].id
    if db.scalar(select(Project.id).where(Project.parent_id == parent, Project.name == "Mantenimiento")) is None:
        db.add(Project(name="Mantenimiento", parent_id=parent))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "reset"):
        sub.add_parser(name).add_argument("username")
    sub.add_parser("init-projects")
    args = parser.parse_args()
    try:
        settings = Settings()
    except (ValueError, KeyError):
        parser.exit(1, "Configuración inválida\n")
    if not settings.database_url:
        parser.exit(1, "Configura DATABASE_URL\n")
    if args.action != "init-projects":
        username = args.username.strip().lower()
        if not USERNAME.fullmatch(username) or not sys.stdin.isatty():
            parser.exit(1, "Usa un nombre válido y una terminal interactiva\n")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Contraseña (12 a 128 caracteres): ")
                confirmation = getpass.getpass("Confirma la contraseña: ")
        except (getpass.GetPassWarning, EOFError):
            parser.exit(1, "Se requiere una terminal con entrada sin eco\n")
        if password != confirmation or not 12 <= len(password) <= 128:
            parser.exit(1, "Las contraseñas deben coincidir y cumplir el rango\n")
        password_hash = HASHER.hash(password)
    engine = database_engine(settings.database_url)
    try:
        with Session(engine) as db, db.begin():
            if args.action == "init-projects":
                init_projects(db)
            else:
                set_password(db, args.action, username, password_hash)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except SQLAlchemyError:
        parser.exit(1, "No se pudo completar la operación. Verifica la conexión y la revisión Alembic.\n")
    finally:
        engine.dispose()
    print("Operación completada")


if __name__ == "__main__":
    main()

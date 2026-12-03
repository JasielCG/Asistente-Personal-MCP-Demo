import re

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.security import HASHER
from app.models.entities import Admin

USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


def lock_admin_creation(db):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(1452391810)"))


def bootstrap_admin(engine, settings):
    """Create at most one administrator without replacing any existing account."""
    if not settings.admin_bootstrap_enabled:
        return False
    if engine is None:
        raise ValueError("Falta la conexión con PostgreSQL")
    with Session(engine) as db, db.begin():
        lock_admin_creation(db)
        if db.get(Admin, 1) is not None:
            return False
        username = settings.admin_username.strip().lower()
        password = settings.admin_password
        if not USERNAME.fullmatch(username) or password is None or not 12 <= len(password) <= 128:
            raise ValueError("Configuración de bootstrap incompleta o inválida")
        db.add(Admin(id=1, username=username, password_hash=HASHER.hash(password.get_secret_value())))
    return True

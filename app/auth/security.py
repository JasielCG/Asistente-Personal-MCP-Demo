import hashlib
import secrets
from datetime import timedelta
from time import time

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.session import database
from app.models.entities import Admin, LoginBudget, WebSession, now

HASHER = PasswordHasher()
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))
WINDOW = 15 * 60
LIMIT = 10


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def verify_origin(request):
    if request.headers.get("origin") != request.app.state.settings.public_origin:
        raise HTTPException(403, "Origen de solicitud inválido")


def consume_attempt(db):
    window = int(time()) // WINDOW
    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    db.execute(insert(LoginBudget).values(id=1, window=window, attempts=0).on_conflict_do_nothing())
    budget = db.scalar(select(LoginBudget).where(LoginBudget.id == 1).with_for_update())
    if budget.window < window:
        budget.window = window
        budget.attempts = 0
    if budget.attempts >= LIMIT:
        raise HTTPException(429, "Inténtalo más tarde",
                            headers={"Retry-After": str(max(1, (budget.window + 1) * WINDOW - int(time())))})
    budget.attempts += 1
    db.commit()


def authenticate(db, username, password, request, response):
    consume_attempt(db)
    # Serialize session issuance with password resets.
    admin = db.scalar(select(Admin).where(Admin.id == 1).with_for_update())
    try:
        HASHER.verify(admin.password_hash if admin else DUMMY_HASH, password)
    except VerifyMismatchError:
        raise HTTPException(401, "Usuario o contraseña incorrectos") from None
    if admin is None or not secrets.compare_digest(admin.username.encode(), username.encode()):
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    if HASHER.check_needs_rehash(admin.password_hash):
        admin.password_hash = HASHER.hash(password)
    settings = request.app.state.settings
    previous = request.cookies.get(settings.cookie_name)
    expired = WebSession.expires_at <= now()
    if previous:
        expired = expired | (WebSession.digest == digest(previous))
    db.execute(delete(WebSession).where(expired))
    token = secrets.token_urlsafe(32)
    hours = settings.session_hours
    session = WebSession(admin_id=admin.id, digest=digest(token), csrf=secrets.token_urlsafe(32),
                         expires_at=now() + timedelta(hours=hours))
    db.add(session)
    db.commit()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=hours * 3600,
        secure=settings.secure_cookie,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"username": admin.username, "csrf": session.csrf}


def current_session(request: Request, db=Depends(database)):
    token = request.cookies.get(request.app.state.settings.cookie_name)
    session = db.get(WebSession, digest(token)) if token else None
    if session is None or session.expires_at <= now():
        raise HTTPException(401, "Inicia sesión")
    return session


def write_session(request: Request, session=Depends(current_session)):
    verify_origin(request)
    csrf = request.headers.get("x-csrf-token", "")
    if not secrets.compare_digest(csrf.encode(), session.csrf.encode()):
        raise HTTPException(403, "Token CSRF inválido")
    return session

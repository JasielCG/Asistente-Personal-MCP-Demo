from contextlib import asynccontextmanager
import logging
from pathlib import Path

from argon2.exceptions import HashingError
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

from app.mcp.oauth import OAuthError
from app.mcp.server import build_mcp

from app.auth.bootstrap import bootstrap_admin
from app.core.config import Settings
from app.core.errors import DomainError
from app.db.session import database_engine
from app.routers import activities, auth, health, oauth

ROOT = Path(__file__).parent
LOGGER = logging.getLogger("uvicorn.error")


def create_app(settings=None):
    settings = settings or Settings()
    production = settings.app_env == "production"

    @asynccontextmanager
    async def lifespan(app):
        engine = database_engine(settings.database_url) if settings.database_url else None
        app.state.engine = engine
        try:
            if settings.admin_bootstrap_enabled:
                try:
                    created = await run_in_threadpool(bootstrap_admin, engine, settings)
                except (ValueError, SQLAlchemyError, HashingError):
                    LOGGER.warning("No se pudo completar el bootstrap del administrador. Revisa la configuración y el esquema.")
                else:
                    if created:
                        LOGGER.info("Administrador inicial creado. Desactiva el bootstrap y retira la contraseña.")
            async with mcp_server.session_manager.run():
                yield
        finally:
            if engine:
                engine.dispose()

    app = FastAPI(title="Asistente Personal", lifespan=lifespan,
                  docs_url=None, redoc_url=None,
                  openapi_url=None if production else "/openapi.json")
    app.state.settings = settings

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'"
        )
        if settings.secure_cookie:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, exc):
        fields = [".".join(map(str, issue["loc"][1:])) for issue in exc.errors()]
        return JSONResponse({"detail": "Revisa los campos: " + ", ".join(fields[:8])}, status_code=422)

    @app.exception_handler(OAuthError)
    async def authorization_error(_, exc):
        return JSONResponse({"error": exc.code}, status_code=exc.status,
                            headers={"Pragma": "no-cache"})

    @app.exception_handler(DomainError)
    async def business_error(_, exc):
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.exception_handler(IntegrityError)
    async def conflict(_, exc):
        return JSONResponse({"detail": "El cambio entra en conflicto con datos existentes"}, status_code=409)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_, exc):
        return JSONResponse({"detail": "Base de datos no disponible"}, status_code=503)

    @app.get("/", include_in_schema=False)
    def portal():
        return FileResponse(ROOT / "templates" / "index.html")

    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(activities.router)
    app.include_router(oauth.router)
    mcp_server, transport = build_mcp(app, settings)
    app.router.routes.append(Route('/mcp', endpoint=transport, methods=['GET', 'POST', 'DELETE']))
    return app

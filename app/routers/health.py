from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

router = APIRouter()
SCHEMA_REVISION = "0004_admin_activation"


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request):
    engine = request.app.state.engine
    if engine is not None:
        try:
            with engine.connect() as connection:
                revisions = connection.scalars(text("SELECT version_num FROM alembic_version")).all()
                if revisions == [SCHEMA_REVISION]:
                    return {"status": "ready"}
        except SQLAlchemyError:
            pass
    return JSONResponse({"status": "unavailable"}, status_code=503)

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import StringConstraints, field_validator

from app.auth.security import authenticate, current_session, verify_origin, write_session
from app.db.session import database
from app.models.entities import Admin
from app.schemas.activity import Input

router = APIRouter(prefix="/auth")


class Credentials(Input):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]

    @field_validator("username")
    @classmethod
    def normalize(cls, value):
        return value.lower()


@router.post("/login")
def login(data: Credentials, request: Request, response: Response, db=Depends(database)):
    verify_origin(request)
    return authenticate(db, data.username, data.password, request, response)


@router.get("/session")
def session_info(session=Depends(current_session), db=Depends(database)):
    return {"username": db.get(Admin, session.admin_id).username, "csrf": session.csrf}


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, session=Depends(write_session), db=Depends(database)):
    settings = request.app.state.settings
    db.delete(session)
    db.commit()
    response.delete_cookie(settings.cookie_name, secure=settings.secure_cookie, httponly=True,
                           samesite="lax", path="/")

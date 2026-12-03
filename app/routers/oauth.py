import re
import secrets
from datetime import timedelta
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import delete, select
from starlette.concurrency import run_in_threadpool

from app.auth.security import digest, current_session, write_session
from app.db.session import database
from app.mcp import oauth
from app.models.entities import now
from app.models.oauth import OAuthCode, OAuthGrant, OAuthRequest
from app.schemas.activity import Input, UtcTimestamp
from pydantic import ConfigDict

router = APIRouter(include_in_schema=False)
PAGE = Template((Path(__file__).parents[1] / "templates" / "oauth.html").read_text())
MAX_FORM = 8192


class Consent(Input):
    transaction: str
    allow: bool


class Connection(Input):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scope: str
    created_at: UtcTimestamp
    refresh_expires_at: UtcTimestamp


def origin(request):
    return request.app.state.settings.public_origin


def resource(request):
    return origin(request) + "/mcp"


def nonce_cookie(request):
    return "__Secure-oauth-request" if request.app.state.settings.secure_cookie else "oauth-request"


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise oauth.OAuthError("invalid_request")
    return result


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request):
    return {"resource": resource(request), "authorization_servers": [origin(request)],
            "scopes_supported": list(oauth.SCOPES), "bearer_methods_supported": ["header"]}


@router.get("/.well-known/oauth-authorization-server")
def server_metadata(request: Request):
    issuer = origin(request)
    return {"issuer": issuer, "authorization_endpoint": issuer + "/oauth/authorize",
            "token_endpoint": issuer + "/oauth/token",
            "response_types_supported": ["code"], "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "client_id_metadata_document_supported": True,
            "authorization_response_iss_parameter_supported": True,
            "code_challenge_methods_supported": ["S256"], "scopes_supported": list(oauth.SCOPES)}


@router.get("/oauth/authorize")
def authorize(request: Request, db=Depends(database)):
    if len(request.scope["query_string"]) > MAX_FORM:
        raise oauth.OAuthError("invalid_request")
    fields = unique_fields(request.query_params.multi_items())
    if fields.get("client_id") != oauth.CLIENT or fields.get("redirect_uri") != oauth.REDIRECT:
        raise oauth.OAuthError("invalid_client")
    state = fields.get("state", "")
    challenge = fields.get("code_challenge", "")
    if (fields.get("response_type") != "code" or fields.get("code_challenge_method") != "S256"
            or not oauth.TOKEN_PATTERN.fullmatch(challenge) or not re.fullmatch(r"[!-~]{1,512}", state)):
        raise oauth.OAuthError("invalid_request")
    if fields.get("resource") != resource(request):
        raise oauth.OAuthError("invalid_target")
    scope = oauth.canonical_scope(fields.get("scope", " ".join(oauth.SCOPES)))
    oauth.verify_chatgpt_client()
    token = secrets.token_urlsafe(32)
    instant = now()
    db.execute(delete(OAuthRequest).where(OAuthRequest.expires_at <= instant))
    db.add(OAuthRequest(digest=digest(token), challenge=challenge, state=state, scope=scope,
                        expires_at=instant + timedelta(minutes=5)))
    db.commit()
    description = "Leer y modificar tus proyectos, tareas y recurrencias." if oauth.WRITE in scope.split() else "Leer tus proyectos, tareas y recurrencias."
    response = HTMLResponse(PAGE.substitute(transaction=escape(token, quote=True), scope=escape(description)))
    response.set_cookie(nonce_cookie(request), token, max_age=300, secure=request.app.state.settings.secure_cookie,
                        httponly=True, samesite="lax", path="/oauth")
    return response


@router.post("/oauth/consent")
def consent(data: Consent, request: Request, response: Response, session=Depends(write_session), db=Depends(database)):
    if (not oauth.TOKEN_PATTERN.fullmatch(data.transaction)
            or not secrets.compare_digest(data.transaction, request.cookies.get(nonce_cookie(request), ""))):
        raise oauth.OAuthError("invalid_request")
    admin = oauth.lock_admin(db)
    oauth.revalidate_session(db, session, admin)
    pending = db.get(OAuthRequest, digest(data.transaction), with_for_update=True)
    if pending is None or pending.expires_at <= now():
        raise oauth.OAuthError("invalid_request")
    db.delete(pending)
    if data.allow:
        code = secrets.token_urlsafe(32)
        db.add(OAuthCode(digest=digest(code), admin_id=admin.id, challenge=pending.challenge,
                         resource=resource(request), scope=pending.scope, expires_at=now() + timedelta(minutes=2)))
        redirect = oauth.callback(origin(request), pending.state, code=code)
    else:
        redirect = oauth.callback(origin(request), pending.state, error="access_denied")
    db.commit()
    response.delete_cookie(nonce_cookie(request), path="/oauth", httponly=True,
                           secure=request.app.state.settings.secure_cookie, samesite="lax")
    return {"redirect": redirect}


@router.post("/oauth/token")
async def token(request: Request, db=Depends(database)):
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media != "application/x-www-form-urlencoded" or request.headers.get("authorization"):
        raise oauth.OAuthError("invalid_request")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FORM:
            raise oauth.OAuthError("invalid_request")
        data.extend(chunk)
    try:
        fields = unique_fields(parse_qsl(data.decode("ascii"), keep_blank_values=True,
                                        strict_parsing=True, max_num_fields=12, errors="strict"))
    except (UnicodeError, ValueError) as exc:
        raise oauth.OAuthError("invalid_request") from exc
    return await run_in_threadpool(oauth.exchange, db, fields, resource(request))


@router.get("/auth/mcp-connections", response_model=list[Connection])
def connections(session=Depends(current_session), db=Depends(database)):
    return db.scalars(select(OAuthGrant).where(
        OAuthGrant.admin_id == session.admin_id, OAuthGrant.refresh_expires_at > now()
    ).order_by(OAuthGrant.created_at.desc())).all()


@router.delete("/auth/mcp-connections/{grant_id}", status_code=204)
def revoke(grant_id: UUID, session=Depends(write_session), db=Depends(database)):
    admin = oauth.lock_admin(db)
    oauth.revalidate_session(db, session, admin)
    db.execute(delete(OAuthGrant).where(OAuthGrant.id == grant_id, OAuthGrant.admin_id == admin.id))
    db.commit()

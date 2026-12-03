"""Authorization for the single, explicitly allowlisted ChatGPT public client."""

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from functools import lru_cache
from time import monotonic
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from sqlalchemy import delete, select

from app.auth.security import digest
from app.models.entities import Admin, WebSession, now
from app.models.oauth import OAuthCode, OAuthGrant

CLIENT = "https://chatgpt.com/oauth/client.json"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
READ = "mcp:read"
WRITE = "mcp:write"
SCOPES = (READ, WRITE)
ACCESS_SECONDS = 3600
REFRESH_DAYS = 30
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class OAuthError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@lru_cache(maxsize=2)
def client_metadata(_bucket):
    # Only the exact, operator-allowlisted public URI is fetched. No client input controls the request.
    with build_opener(NoRedirect).open(CLIENT, timeout=4) as response:
        metadata = json.loads(response.read(32769))
    return (
        metadata.get("client_id") == CLIENT and REDIRECT in metadata.get("redirect_uris", [])
        and "none" in metadata.get("token_endpoint_auth_methods_supported", [])
        and "authorization_code" in metadata.get("grant_types", [])
    )


def verify_chatgpt_client():
    try:
        valid = client_metadata(int(monotonic()) // 600)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise OAuthError("temporarily_unavailable", 503) from exc
    if not valid:
        raise OAuthError("temporarily_unavailable", 503)


def canonical_scope(value):
    requested = set(value.split())
    if not requested <= set(SCOPES) or READ not in requested:
        raise OAuthError("invalid_scope")
    return " ".join(item for item in SCOPES if item in requested)


def token_digest(value):
    if not TOKEN_PATTERN.fullmatch(value or ""):
        raise OAuthError("invalid_grant")
    return digest(value)


def pkce_challenge(verifier):
    if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier or ""):
        raise OAuthError("invalid_grant")
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def callback(issuer, state, **result):
    return REDIRECT + "?" + urlencode({**result, "state": state, "iss": issuer})


def lock_admin(db):
    return db.scalar(select(Admin).where(Admin.id == 1).with_for_update())


def revalidate_session(db, session, admin):
    current = db.get(WebSession, session.digest, populate_existing=True)
    if admin is None or current is None or current.admin_id != admin.id or current.expires_at <= now():
        raise OAuthError("access_denied", 403)


def exchange(db, fields, resource):
    if fields.get("client_id") != CLIENT or {"client_secret", "client_assertion"} & fields.keys():
        raise OAuthError("invalid_client")
    if fields.get("resource") != resource:
        raise OAuthError("invalid_target")
    kind = fields.get("grant_type")
    admin = lock_admin(db)
    if admin is None:
        raise OAuthError("invalid_grant")
    instant = now()

    if kind == "authorization_code":
        if fields.get("redirect_uri") != REDIRECT:
            raise OAuthError("invalid_grant")
        challenge = pkce_challenge(fields.get("code_verifier"))
        code = db.get(OAuthCode, token_digest(fields.get("code")), with_for_update=True)
        if (code is None or code.admin_id != admin.id or code.expires_at <= instant
                or code.resource != resource or not secrets.compare_digest(code.challenge, challenge)):
            raise OAuthError("invalid_grant")
        grant = OAuthGrant(admin_id=admin.id, resource=resource, scope=code.scope,
                           refresh_expires_at=instant + timedelta(days=REFRESH_DAYS))
        db.delete(code)
        db.add(grant)
    elif kind == "refresh_token":
        hashed = token_digest(fields.get("refresh_token"))
        grant = db.scalar(select(OAuthGrant).where(OAuthGrant.refresh_digest == hashed).with_for_update())
        if (grant is None or grant.admin_id != admin.id or grant.resource != resource
                or grant.refresh_expires_at <= instant):
            raise OAuthError("invalid_grant")
        if fields.get("scope"):
            scope = canonical_scope(fields["scope"])
            if not set(scope.split()) <= set(grant.scope.split()):
                raise OAuthError("invalid_scope")
            grant.scope = scope
    else:
        raise OAuthError("unsupported_grant_type")

    access = secrets.token_urlsafe(32)
    refresh = secrets.token_urlsafe(32)
    grant.access_digest = digest(access)
    grant.refresh_digest = digest(refresh)
    expires_in = min(ACCESS_SECONDS, int((grant.refresh_expires_at - instant).total_seconds()))
    grant.access_expires_at = instant + timedelta(seconds=expires_in)
    db.execute(delete(OAuthCode).where(OAuthCode.expires_at <= instant))
    db.execute(delete(OAuthGrant).where(OAuthGrant.refresh_expires_at <= instant))
    db.commit()
    return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer",
            "expires_in": expires_in, "scope": grant.scope}


def valid_grant(db, token, resource):
    try:
        hashed = token_digest(token)
    except OAuthError:
        return None
    return db.scalar(select(OAuthGrant).where(
        OAuthGrant.access_digest == hashed, OAuthGrant.resource == resource,
        OAuthGrant.access_expires_at > now(), OAuthGrant.refresh_expires_at > now(),
    ))

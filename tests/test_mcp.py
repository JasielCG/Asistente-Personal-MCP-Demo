from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import anyio
import httpx2
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.security import digest
from app.mcp import oauth
from app.models.entities import RecurrenceRun, Task, TaskEvent, now
from app.models.oauth import MCPWrite, OAuthGrant
from conftest import ORIGIN

RESOURCE = ORIGIN + "/mcp"
VERIFIER = "z" * 50
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def stable_client_metadata(monkeypatch):
    monkeypatch.setattr(oauth, "client_metadata", lambda _: True)


def start(client, **overrides):
    params = {
        "client_id": oauth.CLIENT, "redirect_uri": oauth.REDIRECT, "response_type": "code",
        "code_challenge_method": "S256", "code_challenge": oauth.pkce_challenge(VERIFIER),
        "resource": RESOURCE, "state": "estado-pruebas",
    }
    return client.get("/oauth/authorize", params={**params, **overrides})


def consent(client, write_headers, *, allow=True):
    transaction = client.cookies["__Secure-oauth-request"]
    return client.post("/oauth/consent", headers=write_headers,
                       json={"transaction": transaction, "allow": allow})


def issue_code(client, headers, **overrides):
    assert start(client, **overrides).status_code == 200
    response = consent(client, headers)
    assert response.status_code == 200
    redirect = urlsplit(response.json()["redirect"])
    assert redirect.geturl().startswith(oauth.REDIRECT + "?")
    data = parse_qs(redirect.query)
    assert data["state"] == ["estado-pruebas"] and data["iss"] == [ORIGIN]
    return data["code"][0]


def exchange(client, code, **overrides):
    return client.post("/oauth/token", data={
        "grant_type": "authorization_code", "client_id": oauth.CLIENT,
        "redirect_uri": oauth.REDIRECT, "resource": RESOURCE, "code": code, "code_verifier": VERIFIER,
        **overrides,
    })


def refresh(client, token, **overrides):
    return client.post("/oauth/token", data={
        "grant_type": "refresh_token", "client_id": oauth.CLIENT, "resource": RESOURCE,
        "refresh_token": token, **overrides,
    })


def raw(client, token=None, **headers):
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/mcp", headers={**ACCEPT, **auth, **headers},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})


async def sdk_call(client, token, action):
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=client.app), base_url=ORIGIN,
                                  headers={"Authorization": f"Bearer {token}"}) as http:
        async with streamable_http_client(RESOURCE, http_client=http) as (read, write):
            async with ClientSession(read, write) as mcp:
                await mcp.initialize()
                return await action(mcp)


def test_discovery_and_credential_isolation(client, write_headers):
    protected = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert protected["resource"] == RESOURCE and protected["authorization_servers"] == [ORIGIN]
    metadata = client.get("/.well-known/oauth-authorization-server").json()
    assert metadata["issuer"] == ORIGIN and metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["authorization_response_iss_parameter_supported"]
    unauth = raw(client)
    assert unauth.status_code == 401
    assert "/.well-known/oauth-protected-resource/mcp" in unauth.headers["www-authenticate"]
    assert raw(client, client.cookies["__Host-session"]).status_code == 401
    result = exchange(client, issue_code(client, write_headers))
    assert result.status_code == 200
    token = result.json()["access_token"]
    assert raw(client, token).status_code == 200
    assert raw(client, token, Origin="https://foreign.example").status_code == 403
    client.cookies.clear()
    assert client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_pkce_redirect_consent_and_code_reuse(client, write_headers):
    assert start(client, redirect_uri=oauth.REDIRECT + "?unexpected=1").status_code == 400
    assert start(client, client_id="https://foreign.example/client.json").status_code == 400
    assert start(client, code_challenge_method="plain").status_code == 400
    assert start(client, scope="mcp:admin").status_code == 400
    assert start(client, resource=ORIGIN + "/api").status_code == 400
    assert start(client).status_code == 200
    assert consent(client, {"Origin": ORIGIN}).status_code == 403
    denied = consent(client, write_headers, allow=False)
    assert parse_qs(urlsplit(denied.json()["redirect"]).query) == {
        "error": ["access_denied"], "state": ["estado-pruebas"], "iss": [ORIGIN],
    }
    code = issue_code(client, write_headers)
    assert exchange(client, code, code_verifier="y" * 50).json()["error"] == "invalid_grant"
    assert exchange(client, code, redirect_uri="https://foreign.example").status_code == 400
    assert exchange(client, code, resource=ORIGIN + "/api").json()["error"] == "invalid_target"
    assert exchange(client, code).status_code == 200
    assert exchange(client, code).json()["error"] == "invalid_grant"


def test_expiry_refresh_rotation_and_revocation(client, write_headers, migrated):
    issued = exchange(client, issue_code(client, write_headers)).json()
    with Session(migrated) as db, db.begin():
        db.execute(update(OAuthGrant).where(OAuthGrant.access_digest == digest(issued["access_token"]))
                   .values(access_expires_at=now() - timedelta(seconds=2)))
    assert raw(client, issued["access_token"]).status_code == 401
    rotated = refresh(client, issued["refresh_token"])
    assert rotated.status_code == 200
    pair = rotated.json()
    assert raw(client, pair["access_token"]).status_code == 200
    assert refresh(client, issued["refresh_token"]).status_code == 400
    connection = client.get("/auth/mcp-connections").json()[0]
    assert "access_token" not in connection and "refresh_token" not in connection
    endpoint = "/auth/mcp-connections/" + connection["id"]
    assert client.delete(endpoint, headers={"Origin": ORIGIN}).status_code == 403
    assert client.delete(endpoint, headers=write_headers).status_code == 204
    assert raw(client, pair["access_token"]).status_code == 401
    assert refresh(client, pair["refresh_token"]).status_code == 400


def test_sdk_tools_and_audited_recurrences(client, write_headers, project, migrated):
    project_id = project.rsplit("/", 1)[1]
    token = exchange(client, issue_code(client, write_headers)).json()["access_token"]
    args = {"project_id": project_id}
    task_payload = {**args, "data": {"title": "Prueba MCP"}, "request_id": str(uuid4())}

    async def protocol(mcp):
        async def call(name, arguments=None):
            result = await mcp.call_tool(name, arguments)
            assert not result.is_error, result.content
            return result.structured_content

        tools = {item.name: item for item in (await mcp.list_tools()).tools}
        assert len(tools) == 20
        assert tools["listar_tareas"].annotations.read_only_hint
        assert not tools["crear_tarea"].annotations.read_only_hint
        assert (await call("listar_proyectos"))["items"][0]["id"] == project_id
        assert (await call("consultar_proyecto", args))["id"] == project_id
        assert (await call("crear_proyecto", {"data": {"name": "Proyecto por MCP"}}))["name"] == "Proyecto por MCP"
        assert (await call("consultar_pendientes_hoy"))["items"] == []
        assert (await call("consultar_proximos_vencimientos"))["items"] == []
        task = await call("crear_tarea", task_payload)
        assert (await call("crear_tarea", task_payload))["id"] == task["id"]
        assert (await mcp.call_tool("crear_tarea", {
            **task_payload, "data": {"title": "Distinto"},
        })).is_error
        assert (await call("listar_tareas", args))["items"][0]["title"] == "Prueba MCP"
        target = {**args, "task_id": task["id"]}
        assert (await call("consultar_tarea", target))["priority"] is None
        assert (await call("obtener_resumen_general"))["open"] == 1
        await call("actualizar_tarea", {**target, "data": {"title": "Editada", "due_date": "2020-01-01"}})
        assert (await call("consultar_tareas_vencidas"))["items"][0]["id"] == task["id"]
        await call("cambiar_estado_tarea", {**target, "data": {"status": "blocked"}})
        assert (await call("consultar_tareas_bloqueadas"))["items"][0]["id"] == task["id"]
        await call("registrar_avance", {**target, "data": {"comment": "Avance MCP"}})
        await call("configurar_recurrencia", {
            **target, "data": {"frequency": "days", "step": 1, "anchor": "2020-01-01"},
        })
        await call("omitir_recurrencia", {**target, "scheduled_for": "2020-01-01"})
        recurrent = await call("consultar_recurrentes")
        rule = recurrent["items"][0]["rule"]
        assert rule["last_confirmed_at"] is None
        today = recurrent["today"]
        await call("reprogramar_recurrencia", {**target, "scheduled_for": rule["next_run"], "next_run": today})
        assert (await call("consultar_recurrentes"))["items"][0]["rule"]["last_confirmed_at"] is None
        await call("confirmar_recurrencia", {**target, "scheduled_for": today})
        audit = await call("consultar_avances", target)
        assert {item["origin"] for item in audit["items"]} == {"mcp"}
        assert {item["admin_id"] for item in audit["items"]} == {1}

    client.portal.call(sdk_call, client, token, protocol)
    with Session(migrated) as db:
        assert db.scalar(select(func.count()).select_from(RecurrenceRun)) == 1
        assert set(db.scalars(select(MCPWrite.origin))) == {"mcp"}
        assert db.scalar(select(func.count()).select_from(Task)) == 1


def test_read_only_cannot_write(client, write_headers):
    token = exchange(client, issue_code(client, write_headers, scope=oauth.READ)).json()["access_token"]

    async def protocol(mcp):
        assert not (await mcp.call_tool("listar_proyectos")).is_error
        assert (await mcp.call_tool("crear_proyecto", {"data": {"name": "Denegado"}})).is_error

    client.portal.call(sdk_call, client, token, protocol)
    assert client.get("/api/projects").json() == []


def test_concurrent_mcp_retries_commit_once(client, write_headers, project, migrated):
    if migrated.dialect.name != "postgresql":
        pytest.skip("Comprueba el bloqueo transaccional con PostgreSQL")
    token = exchange(client, issue_code(client, write_headers)).json()["access_token"]
    payload = {"project_id": project.rsplit("/", 1)[1], "data": {"title": "Única"}, "request_id": str(uuid4())}
    ids = []

    async def protocol(mcp):
        result = await mcp.call_tool("crear_tarea", payload)
        assert not result.is_error
        ids.append(result.structured_content["id"])

    async def concurrent():
        async with anyio.create_task_group() as group:
            for _ in range(2):
                group.start_soon(sdk_call, client, token, protocol)

    client.portal.call(concurrent)
    assert len(ids) == 2 and ids[0] == ids[1]
    with Session(migrated) as db:
        assert db.scalar(select(func.count()).select_from(TaskEvent)) == 1
        assert db.scalar(select(func.count()).select_from(MCPWrite)) == 1

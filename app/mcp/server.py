import json
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from mcp import types
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.security import digest
from app.core.errors import DomainError
from app.mcp import oauth
from app.models.oauth import MCPWrite
from app.schemas.activity import (
    CalendarDate, EventView, Progress, ProjectCreate, ProjectView, Rule, RuleView, RunView,
    StatusChange, TaskWrite,
)
from app.services import activities, recurrences

Limit = Annotated[int, Field(ge=1, le=100)]
Offset = Annotated[int, Field(ge=0, le=100000)]


def serialized(value):
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else str(value)


class Tools:
    def __init__(self, app, endpoint):
        self.app = app
        self.endpoint = endpoint

    def today(self):
        return datetime.now(ZoneInfo(self.app.state.settings.app_timezone)).date()

    async def verify_token(self, token: str) -> AccessToken | None:
        def verify():
            engine = self.app.state.engine
            if engine is not None:
                with Session(engine) as db:
                    grant = oauth.valid_grant(db, token, self.endpoint)
                    if grant is not None:
                        return AccessToken(token=token, client_id=oauth.CLIENT, subject=str(grant.admin_id),
                                           scopes=grant.scope.split(), resource=self.endpoint)
            return None

        return await run_in_threadpool(verify)

    async def invoke(self, action, *args, tool=None, request_id=None):
        context = get_access_token()

        def execute():
            try:
                with Session(self.app.state.engine, expire_on_commit=False) as db, db.begin():
                    # Same lock order as exchange, revocation and password resets.
                    if tool:
                        oauth.lock_admin(db)
                    grant = oauth.valid_grant(db, context.token, self.endpoint) if context else None
                    if grant is None or oauth.READ not in grant.scope.split():
                        raise ToolError("La autorización MCP no está activa")
                    if not tool:
                        return action(db, *args)
                    if oauth.WRITE not in grant.scope.split():
                        raise ToolError("La conexión requiere permiso de escritura")
                    fingerprint = digest(json.dumps(args, sort_keys=True, default=serialized))
                    if request_id is not None:
                        existing = db.scalar(select(MCPWrite).where(
                            MCPWrite.admin_id == grant.admin_id, MCPWrite.tool == tool,
                            MCPWrite.request_id == request_id,
                        ))
                        if existing:
                            if existing.input_digest != fingerprint:
                                raise ToolError("request_id ya se usó con argumentos distintos")
                            return existing.result
                    result = action(db, grant.admin_id, *args)
                    db.add(MCPWrite(admin_id=grant.admin_id, tool=tool, request_id=request_id,
                                    input_digest=fingerprint, result=result))
                    return result
            except DomainError as exc:
                raise ToolError(exc.message) from None
            except IntegrityError:
                raise ToolError("El cambio entra en conflicto con datos existentes") from None
            except SQLAlchemyError:
                raise ToolError("Base de datos no disponible") from None

        return await run_in_threadpool(execute)

    async def listar_proyectos(self, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista proyectos con paginación. Utiliza sus UUID en las siguientes consultas."""
        return await self.invoke(lambda db: {"items": [
            ProjectView.model_validate(row).model_dump(mode="json")
            for row in activities.projects(db, limit=limit, offset=offset)
        ]})

    async def consultar_proyecto(self, project_id: UUID) -> dict[str, Any]:
        """Consulta un proyecto por UUID."""
        return await self.invoke(lambda db: ProjectView.model_validate(
            activities.project(db, project_id)).model_dump(mode="json"))

    async def listar_tareas(self, project_id: UUID, pending: bool = False,
                            limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista las tareas directas de un proyecto. pending limita a tareas abiertas."""
        return await self.invoke(lambda db: {"items": [
            row.model_dump(mode="json") for row in activities.task_views(
                db, activities.tasks(db, project_id, pending, limit=limit, offset=offset))
        ]})

    async def consultar_tarea(self, project_id: UUID, task_id: UUID) -> dict[str, Any]:
        """Consulta una tarea por UUID dentro de su proyecto."""
        return await self.invoke(lambda db: _task_view(db, activities.task(db, project_id, task_id)))

    async def _pending(self, category, limit, offset):
        today = self.today()
        return await self.invoke(lambda db: {"today": today.isoformat(), "items": [
            row.model_dump(mode="json") for row in activities.task_views(
                db, activities.pending_by_deadline(db, today, category, limit=limit, offset=offset))
        ]})

    async def consultar_pendientes_hoy(self, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista las tareas abiertas cuya fecha límite o próxima ocurrencia es hoy."""
        return await self._pending("today", limit, offset)

    async def consultar_tareas_vencidas(self, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista las tareas abiertas con fecha efectiva anterior a hoy."""
        return await self._pending("overdue", limit, offset)

    async def consultar_tareas_bloqueadas(self, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista tareas en estado bloqueado."""
        return await self._pending("blocked", limit, offset)

    async def consultar_proximos_vencimientos(self, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Lista tareas abiertas con vencimiento desde hoy hasta siete días después, inclusive."""
        return await self._pending("upcoming", limit, offset)

    async def consultar_avances(self, project_id: UUID, task_id: UUID,
                                limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Consulta el historial de avances y cambios de una tarea, del más nuevo al más antiguo."""
        return await self.invoke(lambda db: {"items": [
            EventView.model_validate(row).model_dump(mode="json")
            for row in activities.history(db, project_id, task_id, limit=limit, offset=offset)
        ]})

    async def consultar_recurrentes(self, active_only: bool = True, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        """Muestra reglas y próximas ejecuciones, sin registrar ejecuciones."""
        def read(db):
            rows = recurrences.list_recurring(db, active_only=active_only, limit=limit, offset=offset)
            views = activities.task_views(db, [task for task, _ in rows])
            return {"today": self.today().isoformat(), "items": [
                {"task": view.model_dump(mode="json"), "rule": RuleView.model_validate(rule).model_dump(mode="json")}
                for view, (_, rule) in zip(views, rows, strict=True)
            ]}
        return await self.invoke(read)

    async def obtener_resumen_general(self) -> dict[str, Any]:
        """Devuelve las métricas del dashboard y los totales consolidados por proyecto."""
        return await self.invoke(lambda db: activities.dashboard(db, self.today()))

    async def crear_proyecto(self, data: ProjectCreate, request_id: UUID | None = None) -> dict[str, Any]:
        """Crea un proyecto solo a petición expresa. Reutiliza request_id al reintentar."""
        def write(db, _, data):
            return ProjectView.model_validate(activities.create_project(db, data)).model_dump(mode="json")
        return await self.invoke(write, data, tool="crear_proyecto", request_id=request_id)

    async def crear_tarea(self, project_id: UUID, data: TaskWrite, request_id: UUID | None = None) -> dict[str, Any]:
        """Crea una tarea solo a petición expresa. Reutiliza request_id al reintentar."""
        def write(db, admin_id, project_id, data):
            return _task_view(db, activities.create_task(db, project_id, data, admin_id, origin="mcp"))
        return await self.invoke(write, project_id, data, tool="crear_tarea", request_id=request_id)

    async def actualizar_tarea(self, project_id: UUID, task_id: UUID, data: TaskWrite,
                                request_id: UUID | None = None) -> dict[str, Any]:
        """Reemplaza los campos editables. Lee la tarea primero y conserva los campos sin cambios."""
        def write(db, admin_id, project_id, task_id, data):
            return _task_view(db, activities.update_task(db, project_id, task_id, data, admin_id, origin="mcp"))
        return await self.invoke(write, project_id, task_id, data, tool="actualizar_tarea", request_id=request_id)

    async def cambiar_estado_tarea(self, project_id: UUID, task_id: UUID, data: StatusChange,
                                   request_id: UUID | None = None) -> dict[str, Any]:
        """Cambia solo el estado de una tarea a petición expresa."""
        def write(db, admin_id, project_id, task_id, data):
            return _task_view(db, activities.change_status(db, project_id, task_id, data.status, admin_id, origin="mcp"))
        return await self.invoke(write, project_id, task_id, data, tool="cambiar_estado_tarea", request_id=request_id)

    async def registrar_avance(self, project_id: UUID, task_id: UUID, data: Progress,
                                request_id: UUID | None = None) -> dict[str, Any]:
        """Agrega un comentario al historial solo a petición expresa."""
        def write(db, admin_id, project_id, task_id, data):
            activities.add_progress(db, project_id, task_id, data.comment, admin_id, origin="mcp")
            return {"registrado": True}
        return await self.invoke(write, project_id, task_id, data, tool="registrar_avance", request_id=request_id)

    async def configurar_recurrencia(self, project_id: UUID, task_id: UUID, data: Rule,
                                      request_id: UUID | None = None) -> dict[str, Any]:
        """Configura la regla de una tarea. Programar una regla no confirma ejecuciones."""
        def write(db, _, project_id, task_id, data):
            return RuleView.model_validate(recurrences.set_rule(db, project_id, task_id, data)).model_dump(mode="json")
        return await self.invoke(write, project_id, task_id, data, tool="configurar_recurrencia", request_id=request_id)

    async def confirmar_recurrencia(self, project_id: UUID, task_id: UUID, scheduled_for: CalendarDate,
                                     request_id: UUID | None = None) -> dict[str, Any]:
        """Confirma una ejecución únicamente si el usuario indica que efectivamente ocurrió."""
        def write(db, admin_id, project_id, task_id, scheduled_for):
            run = recurrences.confirm(db, project_id, task_id, scheduled_for, self.today(), admin_id, origin="mcp")
            return RunView.model_validate(run).model_dump(mode="json")
        return await self.invoke(write, project_id, task_id, scheduled_for,
                                 tool="confirmar_recurrencia", request_id=request_id)

    async def omitir_recurrencia(self, project_id: UUID, task_id: UUID, scheduled_for: CalendarDate,
                                  request_id: UUID | None = None) -> dict[str, Any]:
        """Omite una ocurrencia a petición expresa sin registrarla como realizada."""
        def write(db, admin_id, project_id, task_id, scheduled_for):
            rule = recurrences.skip(db, project_id, task_id, scheduled_for, self.today(), admin_id, origin="mcp")
            return RuleView.model_validate(rule).model_dump(mode="json")
        return await self.invoke(write, project_id, task_id, scheduled_for, tool="omitir_recurrencia", request_id=request_id)

    async def reprogramar_recurrencia(self, project_id: UUID, task_id: UUID, scheduled_for: CalendarDate,
                                       next_run: CalendarDate, request_id: UUID | None = None) -> dict[str, Any]:
        """Mueve la próxima ejecución a una fecha elegida. No confirma las fechas desplazadas."""
        def write(db, admin_id, project_id, task_id, scheduled_for, next_run):
            rule = recurrences.reschedule(db, project_id, task_id, scheduled_for, next_run,
                                          self.today(), admin_id, origin="mcp")
            return RuleView.model_validate(rule).model_dump(mode="json")
        return await self.invoke(write, project_id, task_id, scheduled_for, next_run,
                                 tool="reprogramar_recurrencia", request_id=request_id)


def _task_view(db, task):
    return activities.task_views(db, [task])[0].model_dump(mode="json")


def build_mcp(app, settings):
    from urllib.parse import urlsplit

    endpoint = settings.public_origin + "/mcp"
    tools = Tools(app, endpoint)
    server = MCPServer("Asistente Personal", token_verifier=tools, auth=AuthSettings(
        issuer_url=settings.public_origin, resource_server_url=endpoint, validate_token_resource=True,
        required_scopes=[oauth.READ],
    ), instructions="Consulta datos sin modificarlos. Ejecuta escrituras únicamente a petición expresa.")
    for names, read_only in [
        (("listar_proyectos", "consultar_proyecto", "listar_tareas", "consultar_tarea",
          "consultar_pendientes_hoy", "consultar_tareas_vencidas", "consultar_tareas_bloqueadas",
          "consultar_proximos_vencimientos", "consultar_avances", "consultar_recurrentes", "obtener_resumen_general"), True),
        (("crear_proyecto", "crear_tarea", "actualizar_tarea", "cambiar_estado_tarea", "registrar_avance",
          "configurar_recurrencia", "confirmar_recurrencia", "omitir_recurrencia", "reprogramar_recurrencia"), False),
    ]:
        scopes = [oauth.READ] if read_only else list(oauth.SCOPES)
        for name in names:
            server.add_tool(getattr(tools, name), name=name, structured_output=True, annotations=types.ToolAnnotations(
                read_only_hint=read_only, destructive_hint=False, open_world_hint=False,
            ), meta={"securitySchemes": [{"type": "oauth2", "scopes": scopes}]})
    transport = server.streamable_http_app(stateless_http=True, json_response=True,
        max_request_body_size=128 * 1024, transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[urlsplit(settings.public_origin).netloc],
            allowed_origins=[settings.public_origin],
        ))
    return server, transport

# Asistente Personal MCP Demo

Espacio privado para gestionar proyectos, tareas, avances y actividades recurrentes. El portal responsive usa HTML, CSS y JavaScript del mismo origen y consume la API REST de FastAPI. SQLAlchemy, PostgreSQL y Alembic gestionan el almacenamiento.

## Empieza en Railway

Sigue la [guía de despliegue y conexión](docs/railway.md). El contenedor prepara PostgreSQL automáticamente antes de aceptar conexiones. Cada instancia empieza con una base propia y vacía.

## Desarrollo

Requisitos: Python 3.12 y una base PostgreSQL local dedicada. Con PostgreSQL iniciado, crea una base vacía y configura su URL en `.env`. En el esquema inicial se crean exclusivamente tablas e índices. Al iniciar el servidor con una URL de PostgreSQL, Alembic prepara el esquema automáticamente. La disponibilidad de datos se comprueba en `/ready`.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
# Configura DATABASE_URL en .env antes de ejecutar Alembic.
python -m app.serve
# En otra terminal, después de que /ready responda 200.
python -m app.admin create administrador
# Opcional. Crea la estructura inicial vacía de proyectos.
python -m app.admin init-projects
```

Abre http://localhost:8000. Usa el origen exacto de `PUBLIC_ORIGIN` en el navegador. El comando `python -m app.admin reset administrador` pide la contraseña nueva por terminal y revoca todas las sesiones. `init-projects` se puede repetir y crea Trabajo, Estudio, Proyectos, Casa y Personal, con Mantenimiento debajo de Casa. Recurrentes es una vista transversal de tareas con una regla configurada.

## Arquitectura y datos

- `app/core`, `app/db` y `app/models` contienen configuración, conexiones y modelos. `app/schemas` valida las entradas y da forma a las respuestas.
- `app/auth` protege el portal y `app/services` contiene las operaciones que reutiliza el servidor MCP. `app/routers` convierte solicitudes HTTP en llamadas a estos servicios. `app/templates` y `app/static` contienen el portal.
- `admins` admite una sola fila. `web_sessions` asocia un hash del token de sesión con el administrador. `login_budget` conserva el límite de intentos entre procesos y reinicios.
- `projects` admite un proyecto padre. Cada fila de `tasks` pertenece a un proyecto. `task_dependencies` vincula tareas del mismo proyecto con claves externas compuestas. El servicio evita dependencias circulares.
- `task_events` guarda actor, origen, fecha, tipo de cambio y comentario. Las ediciones registran solo los campos modificados y sus valores anterior y nuevo. Los eventos anteriores a esta revisión conservan su historial original. El alta, las ediciones y los cambios de estado se registran dentro de la transacción de la tarea.
- `recurrences` describe una regla por tarea y `recurrence_runs` guarda cada ejecución por fecha programada. Una regla semanal se ancla al día de la primera fecha. La confirmación registra únicamente la ejecución elegida. Omitir avanza una fecha y reprogramar mueve la próxima ejecución a partir de hoy, lo que permite dejar atrás un periodo atrasado de una vez. Ambas operaciones se registran en el historial con las fechas anterior y nueva. Después de la siguiente acción se retoma la cadencia original. Los reintentos de una confirmación devuelven la ejecución guardada.
- Proyectos y tareas admiten fuente, identificador externo, fecha de importación y contenido original opcional. Los índices únicos por fuente e identificador y los servicios `import_project` e `import_task` permiten repetir una importación. El primer registro prevalece en los reintentos. El importador futuro deberá mapear los identificadores y resolver los conflictos que afecten claves distintas.

El resumen usa la fecha civil de `APP_TIMEZONE`. El indicador de vencidas cuenta tareas abiertas con fecha anterior a hoy. «Próximos 7 días» incluye hoy y hasta el séptimo día posterior. Para tareas recurrentes abiertas usa la fecha de la próxima ejecución. «Completadas» cuenta tareas en estado Hecho. Los totales por proyecto consolidan todos sus subproyectos. Las métricas generales cuentan cada tarea una sola vez. La lista de un proyecto muestra sus tareas directas y enlaza sus subproyectos. Archivar un proyecto conserva sus tareas y sus historiales.

## API

- Salud pública: `GET /health` y `GET /ready`.
- Sesión web: `POST /auth/login`, `GET /auth/session`, `POST /auth/logout`.
- Resumen y vista transversal: `GET /api/dashboard`, `GET /api/recurrences`.
- Proyectos: `GET|POST /api/projects`, `GET|PUT /api/projects/{project_id}`.
- Tareas: `GET|POST /api/projects/{project_id}/tasks`, `GET|PUT /api/projects/{project_id}/tasks/{task_id}`. El listado admite `?pending=true`.
- Bajo el identificador de tarea: `PATCH /status`, `GET|POST /events`, `GET|PUT /recurrence` `GET|POST /recurrence/runs`, `POST /recurrence/skip` y `POST /recurrence/reschedule`.

La prioridad admite `null`. Enviar una prioridad vacía la deja sin definir. Una prioridad desconocida recibe 422. Omitir y reprogramar reciben `scheduled_for` con la fecha que se está gestionando. Reprogramar recibe también `next_run` con la nueva fecha. Una fecha que ya cambió recibe 409.

Para usar la API web, conserva la cookie de sesión y envía `Origin` y `X-CSRF-Token` en todas las escrituras autenticadas. El token CSRF se obtiene de `/auth/login` o `/auth/session`. El inicio de sesión valida `Origin`. El contrato JSON de OpenAPI está disponible en desarrollo en `/openapi.json`.

## Pruebas

```sh
python -m pytest -q
# Para verificar contra PostgreSQL, define TEST_DATABASE_URL con una base dedicada y vacía.
TEST_DATABASE_URL='postgresql+psycopg://localhost/asistente_test' python -m pytest -q
```

La suite rápida usa SQLite como base de pruebas y ejecuta Alembic. GitHub Actions ejecuta la suite con PostgreSQL y construye la imagen. Cada prueba de integración con PostgreSQL instala y retira el esquema con Alembic. Reserva una base desechable exclusiva para la suite y ejecútala en un solo proceso.

Consulta [el procedimiento de Railway y recuperación](docs/railway.md), [el protocolo y la autorización MCP](app/mcp/README.md) y [las decisiones derivadas de las referencias](docs/arquitectura.md).

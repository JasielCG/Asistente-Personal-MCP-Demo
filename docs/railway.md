# Desplegar tu instancia en Railway

1. Crea tu propia copia de este repositorio. En un proyecto nuevo de Railway añade PostgreSQL y un servicio desde el repositorio. Railway construye el contenedor desde el Dockerfile.
2. Abre el servicio web y en **Settings → Networking → Public Networking** selecciona **Generate Domain**.
3. Configura las variables del servicio web.

   | Variable | Valor |
   | --- | --- |
   | `APP_ENV` | `production` |
   | `DATABASE_URL` | Referencia a la URL privada del PostgreSQL del proyecto, por ejemplo `${{Postgres.DATABASE_URL}}` si el servicio se llama Postgres |
   | `PUBLIC_ORIGIN` | Origen HTTPS del servicio, sin barra final |
   | `APP_TIMEZONE` | Opcional. Predeterminado: `America/Mexico_City` |

4. Despliega. Railway asigna `PORT`. El contenedor aplica Alembic al arrancar, crea el esquema si la base está vacía y hace que `/ready` responda HTTP 200 cuando está listo. Usa una base dedicada a esta instancia.
5. Crea tu administrador. Desde una terminal interactiva en el servicio, ejecuta `python -m app.admin create administrador`. Si usas las variables privadas del servicio, configura `ADMIN_BOOTSTRAP_ENABLED=true`, `ADMIN_USERNAME=administrador` y `ADMIN_PASSWORD` con una contraseña propia de 12 a 128 caracteres, y despliega. Tras comprobar el inicio de sesión, establece `ADMIN_BOOTSTRAP_ENABLED=false`, elimina `ADMIN_PASSWORD` y vuelve a desplegar.

## Conectar ChatGPT

1. En ChatGPT web, ve a Plugins y selecciona la opción para añadir un servidor MCP personalizado si tu cuenta la tiene disponible.
2. Usa `https://TU-DOMINIO/mcp`, selecciona OAuth y usa CIMD si aparece como opción. Inicia sesión con el administrador de tu instancia y autoriza lectura.
3. Pregunta «¿Qué pendientes tengo hoy?». Una instancia nueva empieza vacía. Para registrar tareas desde el chat, autoriza escritura, crea un proyecto de ejemplo y agrega una tarea con vencimiento hoy.

El repositorio incluye el servidor MCP y la aplicación que gestiona la cuenta y el consentimiento. La guía de autorización y revocación está en [app/mcp/README.md](../app/mcp/README.md).

Referencias: [Railway Public Networking](https://docs.railway.com/networking/public-networking) y [servidores MCP personalizados en ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server).

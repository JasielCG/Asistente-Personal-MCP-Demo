# Arquitectura

El portal y el servidor MCP usan los mismos servicios para consultar y modificar tareas. OAuth vincula la conexión MCP con el administrador de la instancia. Los permisos de lectura y escritura se conceden por separado y las escrituras quedan registradas en el historial.

El contenedor prepara el esquema con Alembic antes de aceptar tráfico. PostgreSQL serializa arranques concurrentes sobre la misma base. El chequeo `/ready` valida que el esquema esté en la revisión esperada.

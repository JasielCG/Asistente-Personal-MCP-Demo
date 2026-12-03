# MCP remoto

El endpoint es `/mcp` en el origen HTTPS del portal. Usa Streamable HTTP sin sesiones de transporte. La inicialización, el listado y las llamadas requieren un token Bearer del recurso exacto. La API del portal sigue usando su propia cookie y protección CSRF.

ChatGPT es el cliente OAuth público permitido mediante su documento CIMD oficial. El servidor valida la URL exacta del cliente, el callback estable, el identificador de emisor, el recurso, los permisos y PKCE S256. La pantalla de consentimiento reutiliza la autenticación del administrador. El servidor devuelve el estado original al callback y emite códigos de un solo uso con dos minutos de vigencia. Los tokens de acceso duran hasta una hora. La renovación rota los tokens dentro de una ventana total de treinta días. PostgreSQL conserva los hashes de códigos y tokens. Revocar una conexión desde el portal o restablecer la contraseña corta el acceso MCP y la renovación.

Hay 11 herramientas de lectura y 9 de escritura. Una concesión de solo lectura protege las consultas. Las escrituras requieren adicionalmente `mcp:write` y se registran con actor, hora y origen MCP en la transacción de negocio. Para reintentos, envía el mismo UUID en `request_id` y conserva los argumentos. El identificador y los argumentos repetidos devuelven el resultado de la primera escritura. Para actualizar una tarea, consulta los campos editables y conserva los valores que no quieres cambiar.

En ChatGPT web, abre Plugins, pulsa el botón + y elige Añadir servidor MCP personalizado. Pega la URL HTTPS, elige OAuth y usa CIMD si aparece la opción de registro de cliente. Inicia sesión con el administrador del portal y autoriza la conexión. Para la primera validación, pide listar proyectos. En el portal, Conexiones MCP muestra los permisos, el vencimiento y la revocación.

Fuentes: [autenticación de clientes MCP en ChatGPT](https://developers.openai.com/plugins/build/auth) y [conectar un servidor MCP](https://developers.openai.com/api/docs/guides/custom-mcp-server).

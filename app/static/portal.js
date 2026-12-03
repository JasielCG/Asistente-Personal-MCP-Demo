const view = document.querySelector("#view");
const navigation = document.querySelector("#navigation");
const notice = document.querySelector("#notice");
const statuses = {
  todo: "Por hacer", doing: "En curso", blocked: "Bloqueado",
  waiting: "En espera", done: "Hecho", cancelled: "Cancelado",
};
const priorities = { "": "Sin prioridad", urgent: "Urgente", high: "Alta", medium: "Media", low: "Baja" };
const origins = { portal: "Portal web", mcp: "MCP", migration: "Migración" };
const eventNames = {
  created: "Tarea creada", edited: "Tarea editada", status: "Cambio de estado",
  progress: "Avance", recurrence: "Ejecución confirmada",
  recurrence_skip: "Ocurrencia omitida", recurrence_move: "Ocurrencia reprogramada",
};
const changeLabels = {
  title: "Título", description: "Descripción", priority: "Prioridad", due_date: "Fecha límite",
  assignee: "Responsable", next_step: "Próximo paso", notes: "Notas",
  dependency_ids: "Dependencias", next_run: "Próxima ejecución",
};
let session;
let generation = 0;

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function api(path, method = "GET", data) {
  const headers = {};
  if (data !== undefined) headers["Content-Type"] = "application/json";
  if (session && method !== "GET") headers["X-CSRF-Token"] = session.csrf;
  const response = await fetch(path, {
    method, headers, body: data === undefined ? undefined : JSON.stringify(data),
    credentials: "same-origin", cache: "no-store",
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) throw new ApiError(response.status, result.detail || "No se pudo cargar la información");
  return result;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child !== undefined && child !== null) node.append(child);
  }
  return node;
}

function link(label, href, classes) {
  return el("a", { href, class: classes }, label);
}

function heading(title, action) {
  return el("div", { class: "heading" }, el("h1", { id: "page-title", tabindex: "-1" }, title), action);
}

function panel(...children) {
  return el("section", { class: "panel" }, children.flat());
}

function list(items, empty) {
  return items.length ? el("ul", { class: "rows" }, items) : el("p", { class: "empty" }, empty);
}

function badge(name, code) {
  return el("span", { class: `badge ${code}` }, name);
}

function field(label, name, attrs = {}) {
  const { tag = "input", options, value, ...attributes } = attrs;
  const control = el(tag, { name, ...attributes });
  if (options) {
    for (const [id, text] of Object.entries(options)) control.append(el("option", { value: id }, text));
  }
  if (control.multiple) {
    for (const option of control.options) option.selected = value?.includes(option.value) ?? false;
  } else if (value != null) {
    control.value = value;
  }
  return el("label", {}, label, control);
}

function actions(...items) {
  return el("div", { class: "actions" }, items);
}

function submit(label) {
  return el("button", { type: "submit" }, label);
}

function form(children, save) {
  const node = el("form", { class: "form" }, children);
  node.addEventListener("submit", async (event) => {
    event.preventDefault();
    const buttons = node.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    showError();
    try {
      await save(new FormData(node));
    } catch (error) {
      handleError(error);
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  });
  return node;
}

function showError(message) {
  notice.hidden = !message;
  notice.textContent = message || "";
}

function handleError(error) {
  if (error.status === 401 && session) {
    session = undefined;
    render();
  }
  showError(error instanceof ApiError ? error.message : "No se pudo completar la solicitud. Intenta de nuevo.");
}

function go(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

const projectUrl = (id) => `/api/projects/${encodeURIComponent(id)}`;
const projectHash = (id) => `#proyecto/${encodeURIComponent(id)}`;
const taskUrl = (projectId, id) => `${projectUrl(projectId)}/tasks/${encodeURIComponent(id)}`;
const taskHash = (projectId, id) => `${projectHash(projectId)}/tarea/${encodeURIComponent(id)}`;

function loginPage() {
  return el("section", { class: "panel login" }, heading("Iniciar sesión"),
    form([
      field("Usuario", "username", { required: "", maxlength: 64, autocomplete: "username", autocapitalize: "none" }),
      field("Contraseña", "password", { type: "password", required: "", maxlength: 128, autocomplete: "current-password" }),
      submit("Entrar"),
    ], async (data) => {
      session = await api("/auth/login", "POST", Object.fromEntries(data));
      render();
    }),
  );
}

function projectRows(projects, counts = false) {
  const byParent = new Map();
  for (const project of projects) {
    const siblings = byParent.get(project.parent_id) || [];
    siblings.push(project);
    byParent.set(project.parent_id, siblings);
  }
  function branch(parentId) {
    return (byParent.get(parentId) || []).flatMap((project) => [
      el("li", { class: parentId ? "child" : undefined },
        link(project.name, projectHash(project.id)),
        counts ? el("span", { class: "meta" }, `${project.open} abiertas de ${project.total}`)
          : (project.status === "archived" ? badge("Archivado", "archived") : null)),
      ...branch(project.id),
    ]);
  }
  return branch(null);
}

async function dashboard() {
  const data = await api("/api/dashboard");
  const metrics = {
    open: "Abiertas", completed: "Completadas", overdue: "Vencidas",
    upcoming: "Próximos 7 días", blocked: "Bloqueadas",
  };
  return [
    heading("Resumen"),
    el("div", { class: "metrics" }, Object.entries(metrics).map(([key, title]) =>
      el("div", { class: "metric" }, el("span", {}, title), el("strong", {}, String(data[key]))))),
    panel(el("h2", {}, "Actividades por proyecto"), list(projectRows(data.projects, true), "Todavía no hay proyectos.")),
  ];
}

async function projectsPage() {
  const projects = await api("/api/projects");
  return [heading("Proyectos", link("Nuevo proyecto", "#nuevo-proyecto", "button")),
    panel(list(projectRows(projects), "Todavía no hay proyectos."))];
}

async function projectForm(id) {
  const [projects, current] = await Promise.all([
    api("/api/projects"), id ? api(projectUrl(id)) : Promise.resolve(null),
  ]);
  return [
    link("Volver", id ? projectHash(id) : "#proyectos", "back"),
    heading(id ? "Editar proyecto" : "Nuevo proyecto"),
    panel(form([
      field("Nombre", "name", { maxlength: 120, required: "", value: current?.name }),
      !id && field("Proyecto principal", "parent_id", { tag: "select",
        options: { "": "Ninguno", ...Object.fromEntries(projects.map((p) => [p.id, p.name])) } }),
      field("Descripción", "description", { tag: "textarea", rows: 4, maxlength: 10000, value: current?.description }),
      field("Estado", "status", { tag: "select", options: { active: "Activo", archived: "Archivado" }, value: current?.status }),
      actions(submit("Guardar")),
    ].filter(Boolean), async (data) => {
      const payload = Object.fromEntries(data);
      if (!id) payload.parent_id ||= null;
      const result = await api(id ? projectUrl(id) : "/api/projects", id ? "PUT" : "POST", payload);
      go(projectHash(result.id));
    })),
  ];
}

function taskRows(tasks) {
  return tasks.map((task) => el("li", {},
    link(task.title, taskHash(task.project_id, task.id)),
    actions(badge(statuses[task.status], task.status), badge(priorities[task.priority ?? ""], task.priority ?? ""),
      task.due_date && el("span", { class: "meta" }, task.due_date))));
}

async function projectPage(id, all) {
  const path = projectUrl(id);
  const [project, tasks, projects] = await Promise.all([
    api(path), api(`${path}/tasks?pending=${!all}`), api("/api/projects"),
  ]);
  const children = projects.filter((child) => child.parent_id === id);
  return [
    link("Proyectos", "#proyectos", "back"),
    heading(project.name, actions(link("Editar proyecto", `#editar-proyecto/${id}`, "button secondary"),
      link("Nueva tarea", `${projectHash(id)}/nueva`, "button"))),
    project.description && el("p", { class: "prose" }, project.description),
    children.length ? panel(el("h2", {}, "Subproyectos"), list(children.map((child) =>
      el("li", {}, link(child.name, projectHash(child.id)))))) : null,
    panel(el("div", { class: "heading" }, el("h2", {}, all ? "Todas las tareas" : "Pendientes"),
      link(all ? "Ver pendientes" : "Ver todas", projectHash(id) + (all ? "" : "/todas"))),
    list(taskRows(tasks), all ? "Este proyecto todavía no tiene tareas." : "No hay tareas pendientes.")),
  ];
}

async function taskForm(projectId, id) {
  const [project, tasks, task] = await Promise.all([
    api(projectUrl(projectId)), api(`${projectUrl(projectId)}/tasks`),
    id ? api(taskUrl(projectId, id)) : Promise.resolve(null),
  ]);
  const returnTo = id ? taskHash(projectId, id) : projectHash(projectId);
  const options = Object.fromEntries(tasks.filter((item) => item.id !== id).map((item) => [item.id, item.title]));
  return [
    link(project.name, returnTo, "back"),
    heading(id ? "Editar tarea" : "Nueva tarea"),
    panel(form([
      field("Título", "title", { required: "", maxlength: 200, value: task?.title }),
      el("div", { class: "fields" },
        field("Estado", "status", { tag: "select", options: statuses, value: task?.status || "todo" }),
        field("Prioridad", "priority", { tag: "select", options: priorities, value: task?.priority ?? "" }),
        field("Fecha límite", "due_date", { type: "date", value: task?.due_date }),
        field("Responsable", "assignee", { maxlength: 120, value: task?.assignee })),
      field("Descripción", "description", { tag: "textarea", rows: 4, maxlength: 10000, value: task?.description }),
      field("Próximo paso", "next_step", { tag: "textarea", rows: 2, maxlength: 10000, value: task?.next_step }),
      field("Notas", "notes", { tag: "textarea", rows: 3, maxlength: 10000, value: task?.notes }),
      Object.keys(options).length ? field("Dependencias del proyecto", "dependency_ids", {
        tag: "select", multiple: "", size: 4, options, value: task?.dependency_ids,
      }) : null,
      actions(submit("Guardar tarea"), link("Cancelar", returnTo)),
    ], async (data) => {
      const payload = Object.fromEntries(data);
      payload.due_date ||= null;
      payload.priority ||= null;
      payload.dependency_ids = data.getAll("dependency_ids");
      const result = await api(id ? taskUrl(projectId, id) : `${projectUrl(projectId)}/tasks`, id ? "PUT" : "POST", payload);
      go(taskHash(projectId, result.id));
    })),
  ];
}

function timestamp(iso) {
  const value = new Date(iso);
  return Number.isNaN(value.getTime()) ? iso : value.toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" });
}

function changeValue(field, value, taskNames) {
  if (field === "priority") return priorities[value ?? ""];
  if (Array.isArray(value)) return value.map((id) => taskNames.get(id) ?? id).join(", ") || "—";
  return value || "—";
}

function eventRow(item, username, taskNames) {
  const title = item.kind === "status"
    ? `${statuses[item.from_status]} → ${statuses[item.to_status]}` : eventNames[item.kind];
  const changes = item.changes && el("dl", {}, Object.entries(item.changes).flatMap(([field, values]) => [
    el("dt", {}, el("strong", {}, changeLabels[field] ?? field)),
    el("dd", { class: "prose" }, `Antes: ${changeValue(field, values.before, taskNames)}`),
    el("dd", { class: "prose" }, `Después: ${changeValue(field, values.after, taskNames)}`),
  ]));
  return el("li", {}, el("div", {}, el("strong", {}, title),
    changes ?? (item.comment ? el("div", { class: "prose" }, item.comment) : null)),
    el("span", { class: "meta" }, `${username} · ${origins[item.origin]} · ${timestamp(item.created_at)}`));
}

async function taskPage(projectId, id) {
  const base = taskUrl(projectId, id);
  const hash = taskHash(projectId, id);
  const [project, task, events, rule, tasks] = await Promise.all([
    api(projectUrl(projectId)), api(base), api(`${base}/events`), api(`${base}/recurrence`),
    api(`${projectUrl(projectId)}/tasks`),
  ]);
  const runs = rule ? await api(`${base}/recurrence/runs`) : [];
  const taskNames = new Map(tasks.map((row) => [row.id, row.title]));
  const details = {
    Estado: statuses[task.status], Prioridad: priorities[task.priority ?? ""],
    "Fecha límite": task.due_date, Responsable: task.assignee,
    "Finalizada": task.completed_at && timestamp(task.completed_at),
  };
  return [
    link(project.name, projectHash(projectId), "back"),
    heading(task.title, link("Editar tarea", `${hash}/editar`, "button")),
    panel(el("dl", { class: "details" }, Object.entries(details).map(([label, value]) =>
      el("div", {}, el("dt", {}, label), el("dd", {}, value || "—")))),
    Object.entries({ "Descripción": task.description, "Próximo paso": task.next_step, "Notas": task.notes })
      .filter(([, value]) => value).flatMap(([label, value]) => [el("h2", {}, label), el("p", { class: "prose" }, value)]),
    task.dependency_ids.length ? el("div", {}, el("h2", {}, "Dependencias"), list(tasks
      .filter((row) => task.dependency_ids.includes(row.id))
      .map((row) => el("li", {}, link(row.title, taskHash(projectId, row.id)))))) : null,
    form([field("Actualizar estado", "status", { tag: "select", options: statuses, value: task.status }),
      actions(submit("Actualizar"))], async (data) => {
      await api(`${base}/status`, "PATCH", Object.fromEntries(data));
      render();
    })),
    panel(el("div", { class: "heading" }, el("h2", {}, "Recurrencia"),
      actions(rule ? link("Gestionar ejecuciones", "#recurrentes") : null,
        link(rule ? "Editar regla" : "Programar", `${hash}/recurrencia`))),
    rule ? el("p", {}, `Próxima ejecución: ${rule.next_run}`) : el("p", { class: "empty" }, "Sin programación."),
    rule ? list(runs.map((run) => el("li", {}, run.scheduled_for,
      el("span", { class: "meta" }, timestamp(run.confirmed_at)))), "Aún no hay ejecuciones confirmadas.") : null),
    panel(el("h2", {}, "Historial de avances"),
      form([field("Agregar un avance", "comment", { tag: "textarea", required: "", maxlength: 10000, rows: 3 }),
        actions(submit("Registrar avance"))], async (data) => {
        await api(`${base}/events`, "POST", Object.fromEntries(data));
        render();
      }), list(events.map((item) => eventRow(item, session.username, taskNames)), "Todavía no hay eventos.")),
  ];
}

async function recurrenceForm(projectId, id) {
  const hash = taskHash(projectId, id);
  const url = taskUrl(projectId, id) + "/recurrence";
  const rule = await api(url);
  return [
    link("Detalle de tarea", hash, "back"), heading("Programar recurrencia"),
    panel(form([
      field("Frecuencia", "frequency", { tag: "select", options: { days: "Días", weekly: "Semanas" }, value: rule?.frequency }),
      field("Intervalo", "step", { type: "number", min: 1, max: 365, required: "", value: rule?.step || 1 }),
      field("Primera fecha programada", "anchor", { type: "date", required: "", value: rule?.anchor }),
      el("p", { class: "meta" }, "Para repetir cada lunes, elige Semanas, intervalo 1 y un lunes como primera fecha."),
      actions(submit("Guardar regla"), link("Cancelar", hash)),
    ], async (data) => {
      const payload = Object.fromEntries(data);
      payload.step = Number(payload.step);
      await api(url, "PUT", payload);
      go(hash);
    })),
  ];
}

function recurrenceActions(task, rule, today) {
  const endpoint = `${taskUrl(task.project_id, task.id)}/recurrence`;
  async function apply(action, fields = {}) {
    await api(`${endpoint}/${action}`, "POST", { scheduled_for: rule.next_run, ...fields });
    render();
  }
  const due = rule.next_run <= today;
  return el("div", { class: "recurrence-actions" },
    due ? actions(
      form([submit("Confirmar ejecución")], () => apply("runs")),
      form([el("button", { type: "submit", class: "secondary" }, "Omitir ocurrencia")], () => apply("skip")),
    ) : null,
    el("details", {}, el("summary", {}, "Reprogramar próxima ejecución"),
      form([
        field("Nueva fecha", "next_run", { type: "date", min: today, required: "" }),
        el("p", { class: "meta" }, "Mueve la próxima ejecución y deja atrás las fechas pendientes anteriores a la nueva fecha."),
        actions(submit("Guardar nueva fecha")),
      ], (data) => apply("reschedule", Object.fromEntries(data)))),
  );
}

async function recurrencePage() {
  const [result, projects] = await Promise.all([api("/api/recurrences?active_only=true"), api("/api/projects")]);
  const names = new Map(projects.map((project) => [project.id, project.name]));
  return [
    heading("Recurrentes"),
    panel(list(result.items.map(({ task, rule }) => el("li", {},
      el("div", {}, link(task.title, taskHash(task.project_id, task.id)),
        el("div", { class: "meta" }, `${names.get(task.project_id)} · Próxima: ${rule.next_run}`)),
      recurrenceActions(task, rule, result.today))), "Todavía no hay recurrencias activas.")),
  ];
}

async function connectionsPage() {
  const rows = await api("/auth/mcp-connections");
  return [heading("Conexiones MCP"), panel(list(rows.map((row) => el("li", {},
    el("div", {}, el("strong", {}, "ChatGPT"),
      el("p", { class: "meta" }, row.scope.includes("mcp:write") ? "Lectura y escritura" : "Solo lectura"),
      el("p", { class: "meta" }, `Autorizada: ${timestamp(row.created_at)} · Expira: ${timestamp(row.refresh_expires_at)}`)),
    form([submit("Revocar conexión")], async () => {
      await api(`/auth/mcp-connections/${row.id}`, "DELETE");
      render();
    }))), "No hay conexiones autorizadas."))];
}

function page(parts) {
  const [route, id, section, taskId, action] = parts;
  if (route === "conexiones") return connectionsPage();
  if (route === "proyectos") return projectsPage();
  if (route === "nuevo-proyecto") return projectForm();
  if (route === "editar-proyecto" && id) return projectForm(id);
  if (route === "recurrentes") return recurrencePage();
  if (route === "proyecto" && id) {
    if (section === "nueva") return taskForm(id);
    if (section === "tarea" && taskId) {
      if (action === "editar") return taskForm(id, taskId);
      if (action === "recurrencia") return recurrenceForm(id, taskId);
      return taskPage(id, taskId);
    }
    return projectPage(id, section === "todas");
  }
  return dashboard();
}

async function render() {
  const version = ++generation;
  showError();
  navigation.hidden = !session;
  if (!session) {
    view.replaceChildren(loginPage());
    return;
  }
  const parts = location.hash.slice(1).split("/");
  const section = ["recurrentes", "conexiones"].includes(parts[0]) ? parts[0] : (
    parts[0].includes("proyecto") ? "proyectos" : "inicio");
  for (const item of navigation.querySelectorAll("a")) {
    if (item.hash === `#${section}`) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  view.replaceChildren(el("p", { role: "status" }, "Cargando…"));
  try {
    const nodes = await page(parts);
    if (version === generation) {
      view.replaceChildren(...nodes.filter(Boolean));
      view.querySelector("h1")?.focus({ preventScroll: true });
    }
  } catch (error) {
    if (version === generation) {
      view.replaceChildren(heading("No se pudo abrir esta vista"));
      handleError(error);
    }
  }
}

document.querySelector("#logout").addEventListener("click", async () => {
  try {
    await api("/auth/logout", "POST");
    session = undefined;
    go("#inicio");
  } catch (error) {
    handleError(error);
  }
});

window.addEventListener("hashchange", render);

try {
  session = await api("/auth/session");
  render();
} catch (error) {
  render();
  if (error.status !== 401) handleError(error);
}

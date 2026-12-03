from collections import Counter
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select

from app.core.errors import DomainError
from app.models.entities import Dependency, Project, Recurrence, Task, TaskEvent, now
from app.schemas.activity import TaskView

CLOSED = ("done", "cancelled")


def projects(db, *, limit=None, offset=0):
    query = select(Project).order_by(Project.name, Project.id).limit(limit).offset(offset)
    return db.scalars(query).all()


def activity_deadline():
    return func.coalesce(Recurrence.next_run, Task.due_date)


def pending_by_deadline(db, today, category, *, limit, offset):
    deadline = activity_deadline()
    conditions = {
        "today": deadline == today,
        "overdue": deadline < today,
        "blocked": Task.status == "blocked",
        "upcoming": deadline.between(today, today + timedelta(days=7)),
    }
    query = select(Task).outerjoin(Recurrence, Recurrence.task_id == Task.id).where(
        Task.status.not_in(CLOSED), conditions[category]
    ).order_by(deadline.asc().nulls_last(), Task.title, Task.id).limit(limit).offset(offset)
    return db.scalars(query).all()


def history(db, project_id, task_id, *, limit=None, offset=0):
    task(db, project_id, task_id)
    query = select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(
        TaskEvent.id.desc()
    ).limit(limit).offset(offset)
    return db.scalars(query).all()


def project(db, project_id, *, lock=False):
    query = select(Project).where(Project.id == project_id)
    if lock:
        query = query.with_for_update()
    obj = db.scalar(query)
    if obj is None:
        raise DomainError(404, "Proyecto no encontrado")
    return obj


def create_project(db, data):
    if data.parent_id:
        project(db, data.parent_id)
    obj = Project(**data.model_dump())
    db.add(obj)
    db.flush()
    return obj


def update_project(db, project_id, data):
    obj = project(db, project_id, lock=True)
    for name, value in data.model_dump().items():
        setattr(obj, name, value)
    return obj


def task(db, project_id, task_id, *, lock=False):
    query = select(Task).where(Task.id == task_id, Task.project_id == project_id)
    if lock:
        query = query.with_for_update()
    obj = db.scalar(query)
    if obj is None:
        raise DomainError(404, "Tarea no encontrada en este proyecto")
    return obj


def tasks(db, project_id, pending=False, *, limit=None, offset=0):
    project(db, project_id)
    query = select(Task).where(Task.project_id == project_id)
    if pending:
        query = query.where(Task.status.not_in(CLOSED))
    return db.scalars(query.order_by(Task.due_date.asc().nulls_last(), Task.title, Task.id).limit(limit).offset(offset)).all()


def task_views(db, rows):
    dependencies = {}
    if rows:
        query = select(Dependency).where(Dependency.task_id.in_([row.id for row in rows]))
        for edge in db.scalars(query.order_by(Dependency.requires_id)):
            dependencies.setdefault(edge.task_id, []).append(edge.requires_id)
    return [
        TaskView.model_validate(row).model_copy(update={"dependency_ids": dependencies.get(row.id, [])})
        for row in rows
    ]


def event(db, obj, admin_id, origin, kind, *, before=None, after=None, comment="", changes=None):
    db.add(TaskEvent(task_id=obj.id, admin_id=admin_id, origin=origin, kind=kind,
                     from_status=before, to_status=after, comment=comment, changes=changes))


def set_status(obj, status):
    if status != obj.status:
        obj.status = status
        obj.completed_at = now() if status == "done" else None


def replace_dependencies(db, obj, ids):
    required = set(ids)
    edges = (Dependency.project_id == obj.project_id, Dependency.task_id == obj.id)
    if not required and not db.scalar(select(Dependency.task_id).where(*edges).limit(1)):
        return
    existing = set(db.scalars(select(Task.id).where(Task.project_id == obj.project_id)))
    if not required <= existing:
        raise DomainError(422, "Las dependencias deben pertenecer al mismo proyecto")
    graph: dict[UUID, list[UUID]] = {}
    for edge in db.scalars(select(Dependency).where(Dependency.project_id == obj.project_id)):
        graph.setdefault(edge.task_id, []).append(edge.requires_id)
    pending = list(required)
    visited = set()
    while pending:
        candidate = pending.pop()
        if candidate == obj.id:
            raise DomainError(422, "La dependencia crearía un ciclo")
        if candidate not in visited:
            visited.add(candidate)
            pending.extend(graph.get(candidate, []))
    db.execute(delete(Dependency).where(*edges))
    db.add_all(Dependency(project_id=obj.project_id, task_id=obj.id, requires_id=req) for req in required)


def create_task(db, project_id, data, admin_id, origin="portal"):
    project(db, project_id, lock=True)
    obj = Task(project_id=project_id, **data.model_dump(exclude={"dependency_ids", "status"}))
    set_status(obj, data.status)
    db.add(obj)
    db.flush()
    replace_dependencies(db, obj, data.dependency_ids)
    event(db, obj, admin_id, origin, "created", after=obj.status)
    return obj


def update_task(db, project_id, task_id, data, admin_id, origin="portal"):
    project(db, project_id, lock=True)
    obj = task(db, project_id, task_id, lock=True)
    before = obj.status
    previous = task_views(db, [obj])[0].model_dump(mode="json", exclude={"status"})
    for name, value in data.model_dump(exclude={"dependency_ids", "status"}).items():
        setattr(obj, name, value)
    set_status(obj, data.status)
    required = sorted(set(data.dependency_ids))
    before_ids = previous["dependency_ids"]
    after_ids = [str(value) for value in required]
    if before_ids != after_ids:
        replace_dependencies(db, obj, required)
    updated = data.model_copy(update={"dependency_ids": required}).model_dump(mode="json", exclude={"status"})
    changes = {
        field: {"before": previous[field], "after": value}
        for field, value in updated.items() if previous[field] != value
    }
    if changes:
        obj.updated_at = now()
        event(db, obj, admin_id, origin, "edited", changes=changes)
    if before != obj.status:
        event(db, obj, admin_id, origin, "status", before=before, after=obj.status)
    return obj


def change_status(db, project_id, task_id, status, admin_id, origin="portal"):
    obj = task(db, project_id, task_id, lock=True)
    before = obj.status
    if before != status:
        set_status(obj, status)
        event(db, obj, admin_id, origin, "status", before=before, after=status)
    return obj


def add_progress(db, project_id, task_id, comment, admin_id, origin="portal"):
    obj = task(db, project_id, task_id, lock=True)
    obj.updated_at = now()
    event(db, obj, admin_id, origin, "progress", comment=comment)


def dashboard(db, today: date):
    metrics = Counter(dict.fromkeys(("open", "completed", "overdue", "upcoming", "blocked"), 0))
    horizon = today + timedelta(days=7)
    deadline = activity_deadline()
    total_by_project = Counter()
    open_by_project = Counter()
    query = select(Task.project_id, Task.status, deadline, func.count()).outerjoin(
        Recurrence, Recurrence.task_id == Task.id
    ).group_by(Task.project_id, Task.status, deadline)
    for project_id, status, due, count in db.execute(query):
        total_by_project[project_id] += count
        if status == "done":
            metrics["completed"] += count
        if status in CLOSED:
            continue
        open_by_project[project_id] += count
        metrics["open"] += count
        if status == "blocked":
            metrics["blocked"] += count
        if due and due < today:
            metrics["overdue"] += count
        if due and today <= due <= horizon:
            metrics["upcoming"] += count
    projects = db.scalars(select(Project).order_by(Project.name, Project.id)).all()
    parents = {row.id: row.parent_id for row in projects}
    consolidated_open = open_by_project.copy()
    consolidated_total = total_by_project.copy()
    for project_id, total in total_by_project.items():
        ancestor = parents[project_id]
        while ancestor is not None:
            consolidated_open[ancestor] += open_by_project[project_id]
            consolidated_total[ancestor] += total
            ancestor = parents[ancestor]
    return {**metrics, "projects": [
        {"id": row.id, "name": row.name, "parent_id": row.parent_id,
         "open": consolidated_open[row.id], "total": consolidated_total[row.id]}
        for row in projects
    ]}

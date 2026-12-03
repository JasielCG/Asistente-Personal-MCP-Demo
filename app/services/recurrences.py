from datetime import date, timedelta

from sqlalchemy import func, select

from app.core.errors import DomainError
from app.models.entities import Recurrence, RecurrenceRun, Task, TaskEvent, now
from app.services.activities import CLOSED, event, task


def period(frequency, step):
    return timedelta(days=step * (7 if frequency == "weekly" else 1))


def next_occurrence(anchor, frequency, step, after):
    interval = period(frequency, step)
    return anchor + max(0, (after - anchor) // interval + 1) * interval


def rule(db, project_id, task_id):
    task(db, project_id, task_id)
    return db.get(Recurrence, task_id)


def set_rule(db, project_id, task_id, data):
    task(db, project_id, task_id, lock=True)
    current = db.get(Recurrence, task_id)
    if current and all(getattr(current, key) == value for key, value in data.model_dump().items()):
        return current
    try:
        if current and data.anchor < current.next_run:
            scheduled = next_occurrence(data.anchor, data.frequency, data.step,
                                        current.next_run - timedelta(days=1))
        else:
            scheduled = data.anchor
        scheduled + period(data.frequency, data.step)
    except OverflowError:
        raise DomainError(422, "La programación excede el rango de fechas") from None
    if current is None:
        current = Recurrence(task_id=task_id)
        db.add(current)
    for key, value in data.model_dump().items():
        setattr(current, key, value)
    current.next_run = scheduled
    return current


def locked_rule(db, project_id, task_id):
    obj = task(db, project_id, task_id, lock=True)
    current = db.get(Recurrence, task_id)
    if current is None:
        raise DomainError(404, "La tarea no tiene una recurrencia")
    return obj, current


def require_current(obj, current, scheduled_for):
    if obj.status in CLOSED or scheduled_for != current.next_run:
        raise DomainError(409, "La fecha ya no corresponde a la próxima ocurrencia activa")


def following(current, scheduled_for):
    try:
        return next_occurrence(current.anchor, current.frequency, current.step, scheduled_for)
    except OverflowError:
        raise DomainError(422, "La próxima ejecución excede el rango de fechas") from None


def confirm(db, project_id, task_id, scheduled_for, today, admin_id, origin="portal"):
    obj, current = locked_rule(db, project_id, task_id)
    previous = db.get(RecurrenceRun, (task_id, scheduled_for))
    if previous:
        return previous
    require_current(obj, current, scheduled_for)
    if scheduled_for > today:
        raise DomainError(409, "Aún no se puede confirmar esta fecha")
    current.next_run = following(current, scheduled_for)
    instant = now()
    current.last_confirmed_at = instant
    obj.updated_at = instant
    run = RecurrenceRun(task_id=task_id, scheduled_for=scheduled_for, confirmed_at=instant,
                        admin_id=admin_id, origin=origin)
    db.add(run)
    event(db, obj, admin_id, origin, "recurrence", comment=scheduled_for.isoformat())
    return run


def record_schedule_change(db, obj, current, destination, admin_id, origin, kind):
    previous = current.next_run.isoformat()
    current.next_run = destination
    obj.updated_at = now()
    event(db, obj, admin_id, origin, kind, comment=previous,
          changes={"next_run": {"before": previous, "after": destination.isoformat()}})
    return current


def skip(db, project_id, task_id, scheduled_for, today, admin_id, origin="portal"):
    obj, current = locked_rule(db, project_id, task_id)
    require_current(obj, current, scheduled_for)
    if scheduled_for > today:
        raise DomainError(409, "Aún no se puede omitir esta fecha")
    return record_schedule_change(db, obj, current, following(current, scheduled_for),
                                  admin_id, origin, "recurrence_skip")


def reschedule(db, project_id, task_id, scheduled_for, destination, today, admin_id, origin="portal"):
    obj, current = locked_rule(db, project_id, task_id)
    require_current(obj, current, scheduled_for)
    if destination < today or destination == scheduled_for:
        raise DomainError(422, "Elige una fecha distinta a partir de hoy")
    if destination < scheduled_for:
        confirmed = db.scalar(select(func.max(RecurrenceRun.scheduled_for)).where(
            RecurrenceRun.task_id == task_id
        ))
        skipped = db.scalar(select(func.max(TaskEvent.comment)).where(
            TaskEvent.task_id == task_id, TaskEvent.kind == "recurrence_skip"
        ))
        if ((confirmed and destination <= confirmed)
                or (skipped and destination.isoformat() <= skipped)):
            raise DomainError(422, "La fecha debe ser posterior a las ocurrencias confirmadas u omitidas")
    following(current, destination)
    return record_schedule_change(db, obj, current, destination, admin_id, origin, "recurrence_move")


def list_recurring(db, *, active_only=False, limit=None, offset=0):
    query = select(Task, Recurrence).join(Recurrence, Recurrence.task_id == Task.id)
    if active_only:
        query = query.where(Task.status.not_in(CLOSED))
    return db.execute(query.order_by(Recurrence.next_run, Task.title, Task.id).limit(limit).offset(offset)).all()

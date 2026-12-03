from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.entities import Project, Task, now
from app.services.activities import create_project, create_task


def _import_once(db, model, identity, create):
    query = select(model).where(model.source == identity.source, model.external_id == identity.external_id)
    existing = db.scalar(query)
    if existing:
        return existing, False
    try:
        with db.begin_nested():
            obj = create()
            obj.source = identity.source
            obj.external_id = identity.external_id
            obj.original = identity.original
            obj.imported_at = now()
            db.flush()
    except IntegrityError:
        existing = db.scalar(query)
        if existing is None:
            raise
        return existing, False
    return obj, True


def import_project(db, data, identity):
    return _import_once(db, Project, identity, lambda: create_project(db, data))


def import_task(db, project_id, data, identity, admin_id):
    return _import_once(
        db, Task, identity,
        lambda: create_task(db, project_id, data, admin_id, origin="migration"),
    )

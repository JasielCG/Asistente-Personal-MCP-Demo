from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Task, TaskEvent
from app.schemas.activity import ImportIdentity, ProjectCreate, TaskWrite
from app.services.activities import create_project
from app.services.imports import import_task


def test_concurrent_import_deduplicates_task_and_event(migrated):
    if migrated.dialect.name != "postgresql":
        pytest.skip("La carrera se verifica con bloqueos y savepoints de PostgreSQL")

    with Session(migrated) as db, db.begin():
        project_id = create_project(db, ProjectCreate(name="Concurrencia")).id
    concurrent = Barrier(2)
    identity = ImportIdentity(source="test", external_id="same")

    def insert():
        with Session(migrated) as db, db.begin():
            concurrent.wait(timeout=5)
            task, created = import_task(db, project_id, TaskWrite(title="Única"), identity, 1)
            return task.id, created

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: insert(), range(2)))
    assert results[0][0] == results[1][0]
    assert sorted(created for _, created in results) == [False, True]
    with Session(migrated) as db:
        assert db.scalar(select(func.count()).select_from(Task)) == 1
        assert db.scalar(select(func.count()).select_from(TaskEvent)) == 1

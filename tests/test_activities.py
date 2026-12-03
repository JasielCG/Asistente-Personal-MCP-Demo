from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin import init_projects
from app.models.entities import Project, Task, TaskEvent
from app.schemas.activity import ImportIdentity, ProjectCreate, TaskWrite
from app.services.imports import import_project, import_task
from app.services.recurrences import next_occurrence


def test_task_lifecycle_and_events(client, write_headers, project, task):
    first = client.get(task).json()
    assert first["status"] == "todo" and first["completed_at"] is None
    assert client.put(task, json={"title": "Segunda versión", "status": "doing",
                                  "next_step": "Revisar", "notes": "Nota"},
                      headers=write_headers).json()["next_step"] == "Revisar"
    assert client.post(task + "/events", json={"comment": "Se revisó el borrador"},
                       headers=write_headers).status_code == 204
    complete = client.patch(task + "/status", json={"status": "done"}, headers=write_headers)
    assert complete.json()["completed_at"].endswith("Z")
    assert client.get(project + "/tasks?pending=true").json() == []
    history = client.get(task + "/events").json()
    assert [event["kind"] for event in history] == ["status", "progress", "status", "edited", "created"]
    assert (history[0]["from_status"], history[0]["to_status"]) == ("doing", "done")
    assert history[1]["comment"] == "Se revisó el borrador"
    assert history[1]["admin_id"] == 1 and history[1]["origin"] == "portal"
    reopened = client.patch(task + "/status", json={"status": "blocked"}, headers=write_headers)
    assert reopened.json()["completed_at"] is None
    assert client.get("/api/dashboard").json()["blocked"] == 1


def test_project_scope_and_dependency_cycles(client, write_headers, project, task):
    other_id = client.post("/api/projects", json={"name": "Otro"}, headers=write_headers).json()["id"]
    other = "/api/projects/" + other_id
    task_id = task.rsplit("/", 1)[1]
    wrong = other + "/tasks/" + task_id
    assert client.get(wrong).status_code == 404
    assert client.get(wrong + "/events").status_code == 404
    assert client.patch(wrong + "/status", json={"status": "done"}, headers=write_headers).status_code == 404
    assert client.get(other + "/tasks").json() == []
    assert client.post(other + "/tasks", json={"title": "Depende", "dependency_ids": [task_id]},
                       headers=write_headers).status_code == 422
    dependent = client.post(project + "/tasks", json={"title": "Depende", "dependency_ids": [task_id]},
                            headers=write_headers)
    assert dependent.status_code == 201 and dependent.json()["dependency_ids"] == [task_id]
    assert client.put(task, json={"title": "Ciclo", "dependency_ids": [dependent.json()["id"]]},
                      headers=write_headers).status_code == 422
    assert client.get(task).json()["title"] != "Ciclo"


@pytest.mark.parametrize("invalid", ["2026-02-29", "2026-11-21T00:00:00", 0, "11/21/2026"])
def test_invalid_dates(client, write_headers, project, invalid):
    response = client.post(project + "/tasks", json={"title": "Fecha", "due_date": invalid},
                           headers=write_headers)
    assert response.status_code == 422
    assert client.get(project + "/tasks").json() == []


def test_dashboard_deadlines(client, write_headers, project):
    today = datetime.now(ZoneInfo("America/Mexico_City")).date()
    for title, delta, status in (("Vencida", -1, "todo"), ("Próxima", 7, "blocked"),
                                 ("Lejana", 8, "waiting"), ("Hecha", -4, "done"),
                                 ("Cancelada", -2, "cancelled")):
        result = client.post(project + "/tasks", json={
            "title": title, "status": status, "due_date": (today + timedelta(days=delta)).isoformat(),
        }, headers=write_headers)
        assert result.status_code == 201
    summary = client.get("/api/dashboard").json()
    assert [summary[k] for k in ("open", "completed", "overdue", "upcoming", "blocked")] == [3, 1, 1, 1, 1]
    assert summary["projects"][0]["open"] == 3


def test_recurring_calendar():
    monday = date(2026, 11, 23)
    assert next_occurrence(monday, "weekly", 1, date(2026, 11, 22)) == monday
    assert next_occurrence(monday, "weekly", 1, monday) == date(2026, 11, 30)
    assert next_occurrence(monday, "days", 3, date(2026, 11, 28)) == date(2026, 11, 29)


def test_recurrence_confirmation_and_retries(client, write_headers, task):
    today = datetime.now(ZoneInfo("America/Mexico_City")).date()
    urn = task + "/recurrence"
    anchor = (today - timedelta(days=1)).isoformat()
    rule = {"frequency": "days", "step": 3, "anchor": anchor}
    assert client.put(urn, json=rule, headers=write_headers).status_code == 200
    listing = client.get("/api/recurrences").json()["items"]
    assert listing[0]["rule"]["last_confirmed_at"] is None
    assert client.get(urn + "/runs").json() == []
    wrong = client.post(urn + "/runs", json={"scheduled_for": today.isoformat()}, headers=write_headers)
    assert wrong.status_code == 409
    for _ in range(2):
        assert client.post(urn + "/runs", json={"scheduled_for": anchor}, headers=write_headers).status_code == 200
    assert client.get(task).json()["status"] == "todo"
    assert len(client.get(urn + "/runs").json()) == 1
    assert len([entry for entry in client.get(task + "/events").json() if entry["kind"] == "recurrence"]) == 1
    assert client.put(urn, json=rule, headers=write_headers).json()["next_run"] == (today + timedelta(days=2)).isoformat()


def test_import_idempotency_and_provenance(migrated):
    identity = ImportIdentity(source="test", external_id="legacy-1", original={"nombre": "original"})
    with Session(migrated) as db, db.begin():
        project, inserted = import_project(db, ProjectCreate(name="Primero"), identity)
        assert inserted
        project_id = project.id
        task, inserted = import_task(db, project_id, TaskWrite(title="Primera tarea"), identity, 1)
        assert inserted and task.original == identity.original
        task_id = task.id
    with Session(migrated) as db, db.begin():
        duplicate, inserted = import_project(db, ProjectCreate(name="Otro nombre"), identity)
        assert not inserted and duplicate.id == project_id
        duplicate, inserted = import_task(db, project_id, TaskWrite(title="Otro título"), identity, 1)
        assert not inserted and duplicate.id == task_id and duplicate.imported_at
        assert db.scalar(select(func.count()).select_from(Task)) == 1
        assert [row.origin for row in db.scalars(select(TaskEvent))] == ["migration"]


def test_initial_project_hierarchy_is_explicit_and_repeatable(migrated):
    with Session(migrated) as db, db.begin():
        assert not db.scalars(select(Project)).first()
        init_projects(db)
        init_projects(db)
        records = {project.name: project for project in db.scalars(select(Project))}
        assert set(records) == {"Trabajo", "Estudio", "Proyectos", "Casa", "Personal", "Mantenimiento"}
        assert records["Mantenimiento"].parent_id == records["Casa"].id

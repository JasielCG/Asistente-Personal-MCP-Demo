from datetime import date, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, Table

from app.routers import activities


def test_manage_overdue_occurrences_without_recording_false_runs(client, write_headers, task, monkeypatch):
    monkeypatch.setattr(activities, "local_today", lambda _: date(2026, 11, 22))
    base = task + "/recurrence"
    rule = {"frequency": "weekly", "step": 1, "anchor": "2026-01-05"}
    assert client.put(base, json=rule, headers=write_headers).status_code == 200

    def act(action, scheduled_for, **fields):
        return client.post(base + "/" + action,
                           json={"scheduled_for": scheduled_for, **fields}, headers=write_headers)

    skipped = act("skip", "2026-01-05")
    assert skipped.status_code == 200 and skipped.json()["next_run"] == "2026-01-12"
    assert act("skip", "2026-01-05").status_code == 409
    assert act("runs", "2026-01-05").status_code == 409
    assert act("reschedule", "2026-01-12", next_run="2026-11-21").status_code == 422
    rescheduled = act("reschedule", "2026-01-12", next_run="2026-11-22")
    assert rescheduled.status_code == 200 and rescheduled.json()["next_run"] == "2026-11-22"
    assert act("reschedule", "2026-01-12", next_run="2026-11-22").status_code == 409
    assert rescheduled.json()["last_confirmed_at"] is None
    assert client.get(base + "/runs").json() == []
    assert client.put(base, json=rule, headers=write_headers).json()["next_run"] == "2026-11-22"

    assert act("runs", "2026-11-22").status_code == 200
    assert act("runs", "2026-11-22").status_code == 200
    assert [row["scheduled_for"] for row in client.get(base + "/runs").json()] == ["2026-11-22"]
    assert client.get(base).json()["next_run"] == "2026-11-23"
    assert client.get(task).json()["status"] == "todo"
    history = client.get(task + "/events").json()
    assert [row["kind"] for row in history] == ["recurrence", "recurrence_move", "recurrence_skip", "created"]
    assert history[1]["changes"]["next_run"] == {"before": "2026-01-12", "after": "2026-11-22"}
    assert history[2]["changes"]["next_run"] == {"before": "2026-01-05", "after": "2026-01-12"}
    assert all(row["origin"] == "portal" and row["admin_id"] == 1 for row in history)


def test_edit_audits_all_changed_fields_and_ignores_noops(client, write_headers, project, task):
    dependency = client.post(project + "/tasks", json={"title": "Insumo"}, headers=write_headers).json()["id"]
    data = {
        "title": "Plan revisado", "description": "Detalle", "priority": "high",
        "due_date": "2026-12-01", "assignee": "Operaciones", "notes": "Nota",
        "next_step": "Validar", "dependency_ids": [dependency],
    }
    assert client.put(task, json=data, headers=write_headers).status_code == 200
    assert client.put(task, json={**data, "dependency_ids": [dependency, dependency]},
                      headers=write_headers).status_code == 200
    history = client.get(task + "/events").json()
    assert [row["kind"] for row in history] == ["edited", "created"]
    assert history[0]["origin"] == "portal" and history[0]["admin_id"] == 1
    assert history[0]["created_at"].endswith("Z")
    expected_before = {
        "title": "Revisar entregable", "description": "", "priority": None,
        "due_date": None, "assignee": "", "notes": "", "next_step": "", "dependency_ids": [],
    }
    assert history[0]["changes"] == {
        field: {"before": expected_before[field], "after": value} for field, value in data.items()
    }


def test_priority_is_nullable_and_unknown_values_are_rejected(client, write_headers, project, task):
    assert client.get(task).json()["priority"] is None
    for value in (None, "", "   "):
        response = client.post(project + "/tasks", json={"title": "Sin prioridad", "priority": value},
                               headers=write_headers)
        assert response.status_code == 201 and response.json()["priority"] is None
    assert client.put(task, json={"title": "Con prioridad", "priority": "medium"},
                      headers=write_headers).json()["priority"] == "medium"
    assert client.put(task, json={"title": "No guardar", "priority": "desconocida"},
                      headers=write_headers).status_code == 422
    assert client.get(task).json()["priority"] == "medium"
    assert client.put(task, json={"title": "Sin prioridad"}, headers=write_headers).json()["priority"] is None
    assert client.get(task + "/events").json()[0]["changes"]["priority"] == {"before": "medium", "after": None}


def test_dashboard_rolls_up_subprojects_without_duplicating_general_metrics(client, write_headers):
    def project_id(name, parent_id=None):
        response = client.post("/api/projects", json={"name": name, "parent_id": parent_id}, headers=write_headers)
        assert response.status_code == 201
        return response.json()["id"]

    home = project_id("Casa")
    maintenance = project_id("Mantenimiento", home)
    detail = project_id("Operaciones", maintenance)
    other = project_id("Otro")
    for parent, status in [(home, "todo"), (maintenance, "blocked"), (detail, "done"), (other, "todo")]:
        response = client.post(f"/api/projects/{parent}/tasks", json={"title": "Tarea", "status": status},
                               headers=write_headers)
        assert response.status_code == 201

    summary = client.get("/api/dashboard").json()
    rows = {row["name"]: (row["open"], row["total"]) for row in summary["projects"]}
    assert rows == {"Casa": (2, 3), "Mantenimiento": (1, 2), "Operaciones": (0, 1), "Otro": (1, 1)}
    assert [summary[key] for key in ("open", "completed", "blocked")] == [3, 1, 1]


def test_migration_preserves_existing_events(client, write_headers, migrated):
    if migrated.dialect.name != "postgresql":
        pytest.skip("Verifica la actualización de un esquema preexistente en PostgreSQL")
    config = Config("alembic.ini")
    project_id, task_id = uuid4(), uuid4()
    stamp = datetime(2026, 10, 20)
    with migrated.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0001_initial")
        metadata = MetaData()
        projects, tasks, events = (
            Table(name, metadata, autoload_with=connection) for name in ("projects", "tasks", "task_events")
        )
        connection.execute(projects.insert().values(id=project_id, name="Anterior", description="",
                                                    status="active", created_at=stamp, updated_at=stamp))
        connection.execute(tasks.insert().values(id=task_id, project_id=project_id, title="Anterior",
                                                 status="todo", priority="medium", created_at=stamp, updated_at=stamp,
                                                 description="", assignee="", next_step="", notes=""))
        connection.execute(events.insert().values(task_id=task_id, admin_id=1, kind="edited",
                                                  origin="portal", comment="", created_at=stamp))
        command.upgrade(config, "head")

    url = f"/api/projects/{project_id}/tasks/{task_id}"
    assert client.get(url).json()["priority"] == "medium"
    history = client.get(url + "/events").json()
    assert len(history) == 1 and history[0]["kind"] == "edited" and history[0]["changes"] is None

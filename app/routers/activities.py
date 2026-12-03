from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from app.auth.security import current_session, write_session
from app.db.session import database
from app.models.entities import RecurrenceRun
from app.schemas.activity import (
    ConfirmRun, EventView, Progress, ProjectCreate, ProjectData, ProjectView, RescheduleRun, Rule, RuleView,
    RunView, StatusChange, TaskView, TaskWrite,
)
from app.services import activities as service, recurrences

router = APIRouter(prefix="/api", dependencies=[Depends(current_session)])
projects = "/projects"
project_path = projects + "/{project_id}"
tasks = project_path + "/tasks"
task_path = tasks + "/{task_id}"


def local_today(request):
    return datetime.now(ZoneInfo(request.app.state.settings.app_timezone)).date()


@router.get("/dashboard")
def dashboard(request: Request, db=Depends(database)):
    return service.dashboard(db, local_today(request))


@router.get(projects, response_model=list[ProjectView])
def list_projects(db=Depends(database)):
    return service.projects(db)


@router.post(projects, response_model=ProjectView, status_code=201, dependencies=[Depends(write_session)])
def create_project(data: ProjectCreate, db=Depends(database)):
    result = service.create_project(db, data)
    db.commit()
    return result


@router.get(project_path, response_model=ProjectView)
def get_project(project_id: UUID, db=Depends(database)):
    return service.project(db, project_id)


@router.put(project_path, response_model=ProjectView, dependencies=[Depends(write_session)])
def update_project(project_id: UUID, data: ProjectData, db=Depends(database)):
    obj = service.update_project(db, project_id, data)
    db.commit()
    return obj


@router.get(tasks, response_model=list[TaskView])
def list_tasks(project_id: UUID, pending: bool = False, db=Depends(database)):
    return service.task_views(db, service.tasks(db, project_id, pending))


@router.post(tasks, response_model=TaskView, status_code=201)
def create_task(project_id: UUID, data: TaskWrite, auth=Depends(write_session), db=Depends(database)):
    obj = service.create_task(db, project_id, data, auth.admin_id)
    view = service.task_views(db, [obj])[0]
    db.commit()
    return view


@router.get(task_path, response_model=TaskView)
def get_task(project_id: UUID, task_id: UUID, db=Depends(database)):
    return service.task_views(db, [service.task(db, project_id, task_id)])[0]


@router.put(task_path, response_model=TaskView)
def update_task(project_id: UUID, task_id: UUID, data: TaskWrite,
                auth=Depends(write_session), db=Depends(database)):
    obj = service.update_task(db, project_id, task_id, data, auth.admin_id)
    view = service.task_views(db, [obj])[0]
    db.commit()
    return view


@router.patch(task_path + "/status", response_model=TaskView)
def change_status(project_id: UUID, task_id: UUID, data: StatusChange,
                  auth=Depends(write_session), db=Depends(database)):
    obj = service.change_status(db, project_id, task_id, data.status, auth.admin_id)
    view = service.task_views(db, [obj])[0]
    db.commit()
    return view


@router.get(task_path + "/events", response_model=list[EventView])
def events(project_id: UUID, task_id: UUID, db=Depends(database)):
    return service.history(db, project_id, task_id)


@router.post(task_path + "/events", status_code=204)
def progress(project_id: UUID, task_id: UUID, data: Progress,
             auth=Depends(write_session), db=Depends(database)):
    service.add_progress(db, project_id, task_id, data.comment, auth.admin_id)
    db.commit()


@router.get("/recurrences")
def recurring(request: Request, active_only: bool = False, db=Depends(database)):
    rows = recurrences.list_recurring(db, active_only=active_only)
    views = service.task_views(db, [task for task, _ in rows])
    return {"today": local_today(request), "items": [
        {"task": view, "rule": RuleView.model_validate(rule)}
        for view, (_, rule) in zip(views, rows, strict=True)
    ]}


@router.get(task_path + "/recurrence", response_model=RuleView | None)
def get_rule(project_id: UUID, task_id: UUID, db=Depends(database)):
    return recurrences.rule(db, project_id, task_id)


@router.put(task_path + "/recurrence", response_model=RuleView, dependencies=[Depends(write_session)])
def set_rule(project_id: UUID, task_id: UUID, data: Rule, db=Depends(database)):
    rule = recurrences.set_rule(db, project_id, task_id, data)
    db.commit()
    return rule


@router.get(task_path + "/recurrence/runs", response_model=list[RunView])
def runs(project_id: UUID, task_id: UUID, db=Depends(database)):
    service.task(db, project_id, task_id)
    query = select(RecurrenceRun).where(RecurrenceRun.task_id == task_id).order_by(
        RecurrenceRun.scheduled_for.desc()
    )
    return db.scalars(query).all()


@router.post(task_path + "/recurrence/runs", response_model=RunView)
def confirm(project_id: UUID, task_id: UUID, data: ConfirmRun, request: Request,
            auth=Depends(write_session), db=Depends(database)):
    result = recurrences.confirm(db, project_id, task_id, data.scheduled_for,
                                 local_today(request), auth.admin_id)
    db.commit()
    return result


@router.post(task_path + "/recurrence/skip", response_model=RuleView)
def skip(project_id: UUID, task_id: UUID, data: ConfirmRun, request: Request,
         auth=Depends(write_session), db=Depends(database)):
    result = recurrences.skip(db, project_id, task_id, data.scheduled_for,
                              local_today(request), auth.admin_id)
    db.commit()
    return result


@router.post(task_path + "/recurrence/reschedule", response_model=RuleView)
def reschedule(project_id: UUID, task_id: UUID, data: RescheduleRun, request: Request,
               auth=Depends(write_session), db=Depends(database)):
    result = recurrences.reschedule(db, project_id, task_id, data.scheduled_for, data.next_run,
                                    local_today(request), auth.admin_id)
    db.commit()
    return result

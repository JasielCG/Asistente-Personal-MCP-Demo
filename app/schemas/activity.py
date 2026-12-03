from datetime import date, datetime, timezone
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

Status = Literal["todo", "doing", "blocked", "waiting", "done", "cancelled"]
Priority = Literal["urgent", "high", "medium", "low"]
Origin = Literal["portal", "mcp", "migration"]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=10000)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]


def calendar_date(value):
    if type(value) is date or (isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)):
        return value
    raise ValueError("Usa una fecha en formato AAAA-MM-DD")


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def blank_priority(value):
    return None if isinstance(value, str) and not value.strip() else value


CalendarDate = Annotated[date, BeforeValidator(calendar_date)]
UtcTimestamp = Annotated[datetime, AfterValidator(as_utc)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProjectData(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Description = ""
    status: Literal["active", "archived"] = "active"


class ProjectCreate(ProjectData):
    parent_id: UUID | None = None


class ProjectView(ProjectCreate, Output):
    id: UUID
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class TaskData(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Description = ""
    status: Status = "todo"
    priority: Annotated[Priority | None, BeforeValidator(blank_priority)] = None
    due_date: CalendarDate | None = None
    assignee: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    next_step: Description = ""
    notes: Description = ""


class TaskWrite(TaskData):
    dependency_ids: list[UUID] = Field(default_factory=list, max_length=100)


class TaskView(TaskWrite, Output):
    id: UUID
    project_id: UUID
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    completed_at: UtcTimestamp | None


class StatusChange(Input):
    status: Status


class Progress(Input):
    comment: Comment


class FieldChange(BaseModel):
    before: str | list[str] | None
    after: str | list[str] | None


class EventView(Output):
    id: int
    admin_id: int
    kind: str
    changes: dict[str, FieldChange] | None = None
    from_status: Status | None
    to_status: Status | None
    comment: str
    origin: Origin
    created_at: UtcTimestamp


class Rule(Input):
    frequency: Literal["days", "weekly"]
    step: int = Field(ge=1, le=365)
    anchor: CalendarDate


class RuleView(Rule, Output):
    next_run: CalendarDate
    last_confirmed_at: UtcTimestamp | None


class ConfirmRun(Input):
    scheduled_for: CalendarDate


class RescheduleRun(ConfirmRun):
    next_run: CalendarDate


class RunView(Output):
    scheduled_for: CalendarDate
    confirmed_at: UtcTimestamp
    admin_id: int
    origin: Origin


class ImportIdentity(Input):
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    external_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    original: dict | None = None

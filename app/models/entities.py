from datetime import date, datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index,
    String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Admin(Base):
    __tablename__ = "admins"
    __table_args__ = (CheckConstraint("id = 1", name="ck_single_admin"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class WebSession(Base):
    __tablename__ = "web_sessions"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id", ondelete="CASCADE"))
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(index=True)


class LoginBudget(Base):
    __tablename__ = "login_budget"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    window: Mapped[int] = mapped_column(BigInteger)
    attempts: Mapped[int]


class ImportFields:
    external_id: Mapped[str | None] = mapped_column(String(255))
    source: Mapped[str | None] = mapped_column(String(64))
    imported_at: Mapped[datetime | None]
    original: Mapped[dict | None] = mapped_column(JSON)


class Project(ImportFields, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_project_import"),
        CheckConstraint("status IN ('active','archived')", name="ck_project_status"),
        Index("uq_project_root_name", "name", unique=True,
              postgresql_where=text("parent_id IS NULL"), sqlite_where=text("parent_id IS NULL")),
        UniqueConstraint("parent_id", "name", name="uq_project_child_name"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="active")
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class Task(ImportFields, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_task_import"),
        UniqueConstraint("project_id", "id", name="uq_task_project_id"),
        CheckConstraint("status IN ('todo','doing','blocked','waiting','done','cancelled')",
                        name="ck_task_status"),
        CheckConstraint("priority IN ('urgent','high','medium','low')", name="ck_task_priority"),
        CheckConstraint("(status = 'done') = (completed_at IS NOT NULL)", name="ck_task_completion"),
        Index("ix_task_project_status_due", "project_id", "status", "due_date"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="todo")
    priority: Mapped[str | None] = mapped_column(String(12))
    due_date: Mapped[date | None]
    completed_at: Mapped[datetime | None]
    assignee: Mapped[str] = mapped_column(String(120), default="")
    next_step: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class Dependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(["project_id", "task_id"], ["tasks.project_id", "tasks.id"]),
        ForeignKeyConstraint(["project_id", "requires_id"], ["tasks.project_id", "tasks.id"]),
        CheckConstraint("task_id <> requires_id", name="ck_dependency_self"),
        Index("ix_dependency_required", "project_id", "requires_id"),
    )

    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    requires_id: Mapped[UUID] = mapped_column(primary_key=True)


class TaskEvent(Base):
    __tablename__ = "task_events"
    __table_args__ = (
        CheckConstraint("origin IN ('portal','mcp','migration')", name="ck_event_origin"),
        Index("ix_task_event_order", "task_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"))
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    kind: Mapped[str] = mapped_column(String(16))
    changes: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    from_status: Mapped[str | None] = mapped_column(String(12))
    to_status: Mapped[str | None] = mapped_column(String(12))
    comment: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Recurrence(Base):
    __tablename__ = "recurrences"
    __table_args__ = (
        CheckConstraint("frequency IN ('days','weekly')", name="ck_recurrence_frequency"),
        CheckConstraint("step BETWEEN 1 AND 365", name="ck_recurrence_step"),
    )

    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    frequency: Mapped[str] = mapped_column(String(8))
    step: Mapped[int]
    anchor: Mapped[date]
    next_run: Mapped[date] = mapped_column(index=True)
    last_confirmed_at: Mapped[datetime | None]


class RecurrenceRun(Base):
    __tablename__ = "recurrence_runs"

    task_id: Mapped[UUID] = mapped_column(ForeignKey("recurrences.task_id"), primary_key=True)
    scheduled_for: Mapped[date] = mapped_column(primary_key=True)
    confirmed_at: Mapped[datetime] = mapped_column(default=now)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    origin: Mapped[str] = mapped_column(String(12))

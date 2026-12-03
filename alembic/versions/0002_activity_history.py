"""Guarda el detalle auditable y permite tareas sin prioridad."""

from alembic import op
import sqlalchemy as sa

revision = "0002_activity_history"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("tasks") as batch:
        batch.alter_column("priority", existing_type=sa.String(12), nullable=True)
    op.add_column("task_events", sa.Column("changes", sa.JSON(), nullable=True))


def downgrade():
    tasks = sa.table("tasks", sa.column("priority", sa.String(12)))
    if op.get_bind().scalar(sa.select(sa.literal(1)).where(tasks.c.priority.is_(None)).limit(1)):
        raise RuntimeError("Asigna explícitamente las prioridades faltantes antes de revertir la revisión.")
    with op.batch_alter_table("tasks") as batch:
        batch.alter_column("priority", existing_type=sa.String(12), nullable=False)
    with op.batch_alter_table("task_events") as batch:
        batch.drop_column("changes")

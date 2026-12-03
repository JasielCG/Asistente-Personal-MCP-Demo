"""Esquema inicial."""
from alembic import op
import sqlalchemy as sa


revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('admins',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('username', sa.String(length=64), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.CheckConstraint('id = 1', name='ck_single_admin'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('username')
    )
    op.create_table('login_budget',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('window', sa.BigInteger(), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('projects',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('parent_id', sa.Uuid(), nullable=True),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('source', sa.String(length=64), nullable=True),
        sa.Column('imported_at', sa.DateTime(), nullable=True),
        sa.Column('original', sa.JSON(), nullable=True),
        sa.CheckConstraint("status IN ('active','archived')", name='ck_project_status'),
        sa.ForeignKeyConstraint(['parent_id'], ['projects.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('parent_id', 'name', name='uq_project_child_name'),
        sa.UniqueConstraint('source', 'external_id', name='uq_project_import')
    )
    op.create_index(
        'uq_project_root_name', 'projects', ['name'], unique=True,
        postgresql_where=sa.text('parent_id IS NULL'),
        sqlite_where=sa.text('parent_id IS NULL'),
    )
    op.create_table('tasks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('priority', sa.String(length=12), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('assignee', sa.String(length=120), nullable=False),
        sa.Column('next_step', sa.Text(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('source', sa.String(length=64), nullable=True),
        sa.Column('imported_at', sa.DateTime(), nullable=True),
        sa.Column('original', sa.JSON(), nullable=True),
        sa.CheckConstraint("(status = 'done') = (completed_at IS NOT NULL)", name='ck_task_completion'),
        sa.CheckConstraint("priority IN ('urgent','high','medium','low')", name='ck_task_priority'),
        sa.CheckConstraint("status IN ('todo','doing','blocked','waiting','done','cancelled')", name='ck_task_status'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'id', name='uq_task_project_id'),
        sa.UniqueConstraint('source', 'external_id', name='uq_task_import')
    )
    op.create_index('ix_task_project_status_due', 'tasks', ['project_id', 'status', 'due_date'], unique=False)
    op.create_table('web_sessions',
        sa.Column('digest', sa.String(length=64), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('csrf', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('digest')
    )
    op.create_index(op.f('ix_web_sessions_expires_at'), 'web_sessions', ['expires_at'], unique=False)
    op.create_table('recurrences',
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('frequency', sa.String(length=8), nullable=False),
        sa.Column('step', sa.Integer(), nullable=False),
        sa.Column('anchor', sa.Date(), nullable=False),
        sa.Column('next_run', sa.Date(), nullable=False),
        sa.Column('last_confirmed_at', sa.DateTime(), nullable=True),
        sa.CheckConstraint("frequency IN ('days','weekly')", name='ck_recurrence_frequency'),
        sa.CheckConstraint('step BETWEEN 1 AND 365', name='ck_recurrence_step'),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
        sa.PrimaryKeyConstraint('task_id')
    )
    op.create_index(op.f('ix_recurrences_next_run'), 'recurrences', ['next_run'], unique=False)
    op.create_table('task_dependencies',
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('requires_id', sa.Uuid(), nullable=False),
        sa.CheckConstraint('task_id <> requires_id', name='ck_dependency_self'),
        sa.ForeignKeyConstraint(['project_id', 'requires_id'], ['tasks.project_id', 'tasks.id'], ),
        sa.ForeignKeyConstraint(['project_id', 'task_id'], ['tasks.project_id', 'tasks.id'], ),
        sa.PrimaryKeyConstraint('project_id', 'task_id', 'requires_id')
    )
    op.create_index('ix_dependency_required', 'task_dependencies', ['project_id', 'requires_id'], unique=False)
    op.create_table('task_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('from_status', sa.String(length=12), nullable=True),
        sa.Column('to_status', sa.String(length=12), nullable=True),
        sa.Column('comment', sa.Text(), nullable=False),
        sa.Column('origin', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("origin IN ('portal','mcp','migration')", name='ck_event_origin'),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_task_event_order', 'task_events', ['task_id', 'id'], unique=False)
    op.create_table('recurrence_runs',
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('scheduled_for', sa.Date(), nullable=False),
        sa.Column('confirmed_at', sa.DateTime(), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('origin', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ),
        sa.ForeignKeyConstraint(['task_id'], ['recurrences.task_id'], ),
        sa.PrimaryKeyConstraint('task_id', 'scheduled_for')
    )


def downgrade():
    op.drop_table('recurrence_runs')
    op.drop_index('ix_task_event_order', table_name='task_events')
    op.drop_table('task_events')
    op.drop_index('ix_dependency_required', table_name='task_dependencies')
    op.drop_table('task_dependencies')
    op.drop_index(op.f('ix_recurrences_next_run'), table_name='recurrences')
    op.drop_table('recurrences')
    op.drop_index(op.f('ix_web_sessions_expires_at'), table_name='web_sessions')
    op.drop_table('web_sessions')
    op.drop_index('ix_task_project_status_due', table_name='tasks')
    op.drop_table('tasks')
    op.drop_index('uq_project_root_name', table_name='projects')
    op.drop_table('projects')
    op.drop_table('login_budget')
    op.drop_table('admins')

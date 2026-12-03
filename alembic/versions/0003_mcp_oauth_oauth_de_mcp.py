"""Agrega autorización OAuth y auditoría de escrituras MCP."""
from alembic import op
import sqlalchemy as sa


revision = '0003_mcp_oauth'
down_revision = '0002_activity_history'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('oauth_requests',
        sa.Column('digest', sa.String(length=64), nullable=False),
        sa.Column('challenge', sa.String(length=43), nullable=False),
        sa.Column('state', sa.String(length=512), nullable=False),
        sa.Column('scope', sa.String(length=32), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('digest')
    )
    op.create_index(op.f('ix_oauth_requests_expires_at'), 'oauth_requests', ['expires_at'], unique=False)
    op.create_table('mcp_writes',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('tool', sa.String(length=64), nullable=False),
        sa.Column('request_id', sa.Uuid(), nullable=True),
        sa.Column('input_digest', sa.String(length=64), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('origin', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('admin_id', 'tool', 'request_id', name='uq_mcp_write_request')
    )
    op.create_index(op.f('ix_mcp_writes_admin_id'), 'mcp_writes', ['admin_id'], unique=False)
    op.create_table('oauth_codes',
        sa.Column('digest', sa.String(length=64), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('challenge', sa.String(length=43), nullable=False),
        sa.Column('scope', sa.String(length=32), nullable=False),
        sa.Column('resource', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ),
        sa.PrimaryKeyConstraint('digest')
    )
    op.create_index(op.f('ix_oauth_codes_admin_id'), 'oauth_codes', ['admin_id'], unique=False)
    op.create_index(op.f('ix_oauth_codes_expires_at'), 'oauth_codes', ['expires_at'], unique=False)
    op.create_table('oauth_grants',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('access_digest', sa.String(length=64), nullable=False),
        sa.Column('refresh_digest', sa.String(length=64), nullable=False),
        sa.Column('resource', sa.Text(), nullable=False),
        sa.Column('scope', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('access_expires_at', sa.DateTime(), nullable=False),
        sa.Column('refresh_expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('access_digest'),
        sa.UniqueConstraint('refresh_digest')
    )
    op.create_index(op.f('ix_oauth_grants_admin_id'), 'oauth_grants', ['admin_id'], unique=False)
    op.create_index(op.f('ix_oauth_grants_refresh_expires_at'), 'oauth_grants', ['refresh_expires_at'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_oauth_grants_refresh_expires_at'), table_name='oauth_grants')
    op.drop_index(op.f('ix_oauth_grants_admin_id'), table_name='oauth_grants')
    op.drop_table('oauth_grants')
    op.drop_index(op.f('ix_oauth_codes_expires_at'), table_name='oauth_codes')
    op.drop_index(op.f('ix_oauth_codes_admin_id'), table_name='oauth_codes')
    op.drop_table('oauth_codes')
    op.drop_index(op.f('ix_mcp_writes_admin_id'), table_name='mcp_writes')
    op.drop_table('mcp_writes')
    op.drop_index(op.f('ix_oauth_requests_expires_at'), table_name='oauth_requests')
    op.drop_table('oauth_requests')

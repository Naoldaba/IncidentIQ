"""event and incident core

Phase 2 tables (SRS §9.1, §9.2): raw_payloads (raw inbound payloads stored apart
from normalized fields), incidents (grouped, lifecycle-tracked units of work),
and events (normalized, redacted monitoring signals). Enforces per-workspace
event idempotency via a unique (workspace_id, dedup_key) constraint (FR-06).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'raw_payloads',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('source', sa.String(length=32), nullable=False),
        sa.Column('content', sa.JSON(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_raw_payloads_workspace_id'), 'raw_payloads', ['workspace_id'], unique=False)

    op.create_table(
        'incidents',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('service_id', sa.Uuid(), nullable=True),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('severity', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('service_name', sa.String(length=200), nullable=False),
        sa.Column('environment', sa.String(length=64), nullable=True),
        sa.Column('fingerprint', sa.String(length=255), nullable=True),
        sa.Column('grouping_key', sa.String(length=600), nullable=False),
        sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_count', sa.Integer(), nullable=False),
        sa.Column('parent_incident_id', sa.Uuid(), nullable=True),
        sa.Column('assignee_id', sa.Uuid(), nullable=True),
        sa.Column('origin', sa.String(length=32), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['service_id'], ['services.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['parent_incident_id'], ['incidents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_incidents_workspace_id'), 'incidents', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_incidents_service_id'), 'incidents', ['service_id'], unique=False)
    op.create_index(op.f('ix_incidents_service_name'), 'incidents', ['service_name'], unique=False)
    op.create_index(op.f('ix_incidents_environment'), 'incidents', ['environment'], unique=False)
    op.create_index(op.f('ix_incidents_fingerprint'), 'incidents', ['fingerprint'], unique=False)
    op.create_index(op.f('ix_incidents_grouping_key'), 'incidents', ['grouping_key'], unique=False)
    op.create_index(op.f('ix_incidents_parent_incident_id'), 'incidents', ['parent_incident_id'], unique=False)

    op.create_table(
        'events',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('incident_id', sa.Uuid(), nullable=True),
        sa.Column('service_id', sa.Uuid(), nullable=True),
        sa.Column('source', sa.String(length=32), nullable=False),
        sa.Column('event_type', sa.String(length=32), nullable=False),
        sa.Column('dedup_key', sa.String(length=255), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('level', sa.String(length=32), nullable=True),
        sa.Column('culprit', sa.String(length=500), nullable=True),
        sa.Column('service_name', sa.String(length=200), nullable=False),
        sa.Column('environment', sa.String(length=64), nullable=True),
        sa.Column('release', sa.String(length=255), nullable=True),
        sa.Column('platform', sa.String(length=64), nullable=True),
        sa.Column('error_type', sa.String(length=255), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('stack_trace', sa.Text(), nullable=True),
        sa.Column('fingerprint', sa.String(length=255), nullable=True),
        sa.Column('trace_id', sa.String(length=255), nullable=True),
        sa.Column('raw_payload_id', sa.Uuid(), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['service_id'], ['services.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['raw_payload_id'], ['raw_payloads.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('workspace_id', 'dedup_key', name='uq_event_dedup'),
    )
    op.create_index(op.f('ix_events_workspace_id'), 'events', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_events_incident_id'), 'events', ['incident_id'], unique=False)
    op.create_index(op.f('ix_events_service_id'), 'events', ['service_id'], unique=False)
    op.create_index(op.f('ix_events_service_name'), 'events', ['service_name'], unique=False)
    op.create_index(op.f('ix_events_environment'), 'events', ['environment'], unique=False)
    op.create_index(op.f('ix_events_fingerprint'), 'events', ['fingerprint'], unique=False)
    op.create_index(op.f('ix_events_trace_id'), 'events', ['trace_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_events_trace_id'), table_name='events')
    op.drop_index(op.f('ix_events_fingerprint'), table_name='events')
    op.drop_index(op.f('ix_events_environment'), table_name='events')
    op.drop_index(op.f('ix_events_service_name'), table_name='events')
    op.drop_index(op.f('ix_events_service_id'), table_name='events')
    op.drop_index(op.f('ix_events_incident_id'), table_name='events')
    op.drop_index(op.f('ix_events_workspace_id'), table_name='events')
    op.drop_table('events')

    op.drop_index(op.f('ix_incidents_parent_incident_id'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_grouping_key'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_fingerprint'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_environment'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_service_name'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_service_id'), table_name='incidents')
    op.drop_index(op.f('ix_incidents_workspace_id'), table_name='incidents')
    op.drop_table('incidents')

    op.drop_index(op.f('ix_raw_payloads_workspace_id'), table_name='raw_payloads')
    op.drop_table('raw_payloads')

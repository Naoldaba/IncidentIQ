"""investigation findings

Phase 4 tables (SRS §9.1, FR-16/20/23/24): incident_relations (correlation links
between incidents), change_references (commits/PRs the Repository Intelligence
Agent linked to an incident — never marked as proof), and hypotheses (the RCA
Agent's ranked competing root-cause hypotheses with supporting/contradicting/
missing evidence). All are workspace-scoped and tied to the investigation run and
the task that produced them (provenance, §9.2).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'incident_relations',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('investigation_id', sa.Uuid(), nullable=False),
        sa.Column('produced_by_task_id', sa.Uuid(), nullable=True),
        sa.Column('source_incident_id', sa.Uuid(), nullable=False),
        sa.Column('related_incident_id', sa.Uuid(), nullable=False),
        sa.Column('relation_type', sa.String(length=16), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('signals', sa.JSON(), nullable=True),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['investigation_id'], ['investigations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['produced_by_task_id'], ['agent_tasks.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['source_incident_id'], ['incidents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['related_incident_id'], ['incidents.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_incident_relations_workspace_id'), 'incident_relations', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_incident_relations_investigation_id'), 'incident_relations', ['investigation_id'], unique=False)
    op.create_index(op.f('ix_incident_relations_source_incident_id'), 'incident_relations', ['source_incident_id'], unique=False)
    op.create_index(op.f('ix_incident_relations_related_incident_id'), 'incident_relations', ['related_incident_id'], unique=False)

    op.create_table(
        'change_references',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('investigation_id', sa.Uuid(), nullable=False),
        sa.Column('incident_id', sa.Uuid(), nullable=False),
        sa.Column('produced_by_task_id', sa.Uuid(), nullable=True),
        sa.Column('repo_full_name', sa.String(length=255), nullable=False),
        sa.Column('change_type', sa.String(length=16), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=False),
        sa.Column('title', sa.Text(), nullable=True),
        sa.Column('author', sa.String(length=255), nullable=True),
        sa.Column('url', sa.String(length=500), nullable=True),
        sa.Column('changed_files', sa.JSON(), nullable=True),
        sa.Column('changed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('signals', sa.JSON(), nullable=True),
        sa.Column('correlation_rationale', sa.Text(), nullable=True),
        sa.Column('is_proof', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['investigation_id'], ['investigations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['produced_by_task_id'], ['agent_tasks.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_change_references_workspace_id'), 'change_references', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_change_references_investigation_id'), 'change_references', ['investigation_id'], unique=False)
    op.create_index(op.f('ix_change_references_incident_id'), 'change_references', ['incident_id'], unique=False)

    op.create_table(
        'hypotheses',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('investigation_id', sa.Uuid(), nullable=False),
        sa.Column('incident_id', sa.Uuid(), nullable=False),
        sa.Column('produced_by_task_id', sa.Uuid(), nullable=True),
        sa.Column('rank', sa.Integer(), nullable=False),
        sa.Column('statement', sa.Text(), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('supporting_evidence', sa.JSON(), nullable=True),
        sa.Column('contradicting_evidence', sa.JSON(), nullable=True),
        sa.Column('missing_information', sa.JSON(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['investigation_id'], ['investigations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['produced_by_task_id'], ['agent_tasks.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_hypotheses_workspace_id'), 'hypotheses', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_hypotheses_investigation_id'), 'hypotheses', ['investigation_id'], unique=False)
    op.create_index(op.f('ix_hypotheses_incident_id'), 'hypotheses', ['incident_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_hypotheses_incident_id'), table_name='hypotheses')
    op.drop_index(op.f('ix_hypotheses_investigation_id'), table_name='hypotheses')
    op.drop_index(op.f('ix_hypotheses_workspace_id'), table_name='hypotheses')
    op.drop_table('hypotheses')

    op.drop_index(op.f('ix_change_references_incident_id'), table_name='change_references')
    op.drop_index(op.f('ix_change_references_investigation_id'), table_name='change_references')
    op.drop_index(op.f('ix_change_references_workspace_id'), table_name='change_references')
    op.drop_table('change_references')

    op.drop_index(op.f('ix_incident_relations_related_incident_id'), table_name='incident_relations')
    op.drop_index(op.f('ix_incident_relations_source_incident_id'), table_name='incident_relations')
    op.drop_index(op.f('ix_incident_relations_investigation_id'), table_name='incident_relations')
    op.drop_index(op.f('ix_incident_relations_workspace_id'), table_name='incident_relations')
    op.drop_table('incident_relations')

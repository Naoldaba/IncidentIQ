"""add job_title to users

Revision ID: 2293bee136de
Revises: bf1f3cee425d
Create Date: 2026-11-28 10:54:29.199572
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '2293bee136de'
down_revision: str | None = 'bf1f3cee425d'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('job_title', sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'job_title')

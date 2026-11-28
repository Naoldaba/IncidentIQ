"""add avatar_url to users

Revision ID: 503de073fd7f
Revises: 6146fad28ff7
Create Date: 2026-11-28 17:57:32.916949
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '503de073fd7f'
down_revision: str | None = '6146fad28ff7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('avatar_url', sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'avatar_url')

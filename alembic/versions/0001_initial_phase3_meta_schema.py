"""Initial Phase 3 MetaDB schema (8 tables: users..jobs).

Revision ID: 0001_initial_phase3
Revises:
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
from app.core.meta_db import Base

revision = "0001_initial_phase3"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)

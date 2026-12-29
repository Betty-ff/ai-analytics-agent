"""Widen jobs.result_ref from VARCHAR(512) to TEXT for PostgreSQL JSON result storage.

Revision ID: 0002_widen_job_result_ref
Revises: 0001_initial_phase3
Create Date: 2026-12-27
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_widen_job_result_ref"
down_revision = "0001_initial_phase3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        return
    op.alter_column("jobs", "result_ref", existing_type=sa.String(512), type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        return
    op.alter_column("jobs", "result_ref", existing_type=sa.Text(), type_=sa.String(512), existing_nullable=True)

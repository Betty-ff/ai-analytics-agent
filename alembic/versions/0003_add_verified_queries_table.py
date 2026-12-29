"""Add verified_queries table for workspace/schema_pack-scoped controlled SQL templates.

Revision ID: 0003_add_verified_queries
Revises: 0002_widen_job_result_ref
Create Date: 2026-12-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_add_verified_queries"
down_revision = "0002_widen_job_result_ref"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("verified_queries"):
        return

    op.create_table(
        "verified_queries",
        sa.Column("id", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=32), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("schema_pack", sa.String(length=64), nullable=False, server_default="builtin"),
        sa.Column(
            "dataset_id",
            sa.String(length=32),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("question_pattern", sa.Text(), nullable=False),
        sa.Column("normalized_question", sa.String(length=512), nullable=False),
        sa.Column("aliases_json", sa.Text(), nullable=True),
        sa.Column("sql_template", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_hit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_verified_queries_workspace_id", "verified_queries", ["workspace_id"])
    op.create_index("ix_verified_queries_schema_pack", "verified_queries", ["schema_pack"])
    op.create_index("ix_verified_queries_dataset_id", "verified_queries", ["dataset_id"])
    op.create_index("ix_verified_queries_normalized_question", "verified_queries", ["normalized_question"])
    op.create_index("ix_verified_queries_status", "verified_queries", ["status"])
    op.create_index("ix_vq_ws_pack_status", "verified_queries", ["workspace_id", "schema_pack", "status"])
    op.create_index("ix_vq_ws_pack_norm", "verified_queries", ["workspace_id", "schema_pack", "normalized_question"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("verified_queries"):
        return

    for idx_name in (
        "ix_vq_ws_pack_norm",
        "ix_vq_ws_pack_status",
        "ix_verified_queries_status",
        "ix_verified_queries_normalized_question",
        "ix_verified_queries_dataset_id",
        "ix_verified_queries_schema_pack",
        "ix_verified_queries_workspace_id",
    ):
        op.drop_index(idx_name, table_name="verified_queries")
    op.drop_table("verified_queries")

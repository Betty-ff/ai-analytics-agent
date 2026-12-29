"""Add message_feedback table for closed-loop Q&A feedback and Badcase promotion.

Revision ID: 0004_add_message_feedback
Revises: 0003_add_verified_queries
Create Date: 2026-12-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_add_message_feedback"
down_revision = "0003_add_verified_queries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("message_feedback"):
        return

    op.create_table(
        "message_feedback",
        sa.Column("id", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=32), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.String(length=32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "conversation_id",
            sa.String(length=32),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.String(length=32),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(length=32),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("schema_pack", sa.String(length=64), nullable=False, server_default="builtin"),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("answer_excerpt", sa.Text(), nullable=True),
        sa.Column("original_sql", sa.Text(), nullable=True),
        sa.Column("route_layer", sa.String(length=64), nullable=True),
        sa.Column("rating", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("expected_note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("corrected_sql", sa.Text(), nullable=True),
        sa.Column(
            "verified_query_id",
            sa.String(length=32),
            sa.ForeignKey("verified_queries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_by", sa.String(length=32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "message_id", name="uq_feedback_user_message"),
    )
    op.create_index("ix_message_feedback_workspace_id", "message_feedback", ["workspace_id"])
    op.create_index("ix_message_feedback_user_id", "message_feedback", ["user_id"])
    op.create_index("ix_message_feedback_conversation_id", "message_feedback", ["conversation_id"])
    op.create_index("ix_message_feedback_message_id", "message_feedback", ["message_id"])
    op.create_index("ix_message_feedback_dataset_id", "message_feedback", ["dataset_id"])
    op.create_index("ix_message_feedback_rating", "message_feedback", ["rating"])
    op.create_index("ix_message_feedback_status", "message_feedback", ["status"])
    op.create_index("ix_feedback_ws_status", "message_feedback", ["workspace_id", "status"])
    op.create_index("ix_feedback_rating_status", "message_feedback", ["rating", "status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("message_feedback"):
        return

    for idx_name in (
        "ix_feedback_rating_status",
        "ix_feedback_ws_status",
        "ix_message_feedback_status",
        "ix_message_feedback_rating",
        "ix_message_feedback_dataset_id",
        "ix_message_feedback_message_id",
        "ix_message_feedback_conversation_id",
        "ix_message_feedback_user_id",
        "ix_message_feedback_workspace_id",
    ):
        op.drop_index(idx_name, table_name="message_feedback")
    op.drop_table("message_feedback")

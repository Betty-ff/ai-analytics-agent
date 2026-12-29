"""系统元数据库（SQLAlchemy）— 与业务分析数据库 ecommerce.db 完全分离。

默认使用 SQLite 文件 ``data/app_meta.db``，生产环境可通过环境变量
``META_DB_URL`` 无缝切换至 PostgreSQL（例如 ``postgresql+psycopg://...``）。
"""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_META_DB_PATH = os.path.join(
    os.environ.get("STORAGE_ROOT", os.path.join(_BASE_DIR, "storage")),
    "meta",
    "app_meta.db",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    """元数据库 ORM 基类。"""


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(128), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    db_path: Mapped[str] = mapped_column(String(512), nullable=False)
    artifacts_dir: Mapped[str] = mapped_column(String(512), nullable=False)
    schema_pack: Mapped[str] = mapped_column(String(64), nullable=False, default="builtin")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    version_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=False)
    dataset_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("datasets.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="新对话")
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sql_used: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_trace_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_snapshot_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ReportRecord(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=False)
    dataset_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("datasets.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="分析报告")
    sections_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    use_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    pdf_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    md_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    html_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cache_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_reports_workspace_cache", "workspace_id", "cache_key"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=True)
    workspace_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("workspaces.id"), index=True, nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=False)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), index=True, nullable=False, default="pending")
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    result_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_msg: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class VerifiedQuery(Base):
    __tablename__ = "verified_queries"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    schema_pack: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="builtin")
    dataset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="SET NULL"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    question_pattern: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_question: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    aliases_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sql_template: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), index=True, nullable=False, default="active")
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_vq_ws_pack_status", "workspace_id", "schema_pack", "status"),
        Index("ix_vq_ws_pack_norm", "workspace_id", "schema_pack", "normalized_question"),
    )


class MessageFeedback(Base):
    __tablename__ = "message_feedback"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True, nullable=False)
    conversation_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    message_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("messages.id", ondelete="CASCADE"), index=True, nullable=False
    )
    dataset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="SET NULL"), index=True, nullable=True
    )
    schema_pack: Mapped[str] = mapped_column(String(64), nullable=False, default="builtin")
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    answer_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    route_layer: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rating: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), index=True, nullable=False, default="pending")
    corrected_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_query_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("verified_queries.id", ondelete="SET NULL"), nullable=True
    )
    resolved_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "message_id", name="uq_feedback_user_message"),
        Index("ix_feedback_ws_status", "workspace_id", "status"),
        Index("ix_feedback_rating_status", "rating", "status"),
    )


def _enable_sqlite_fk(dbapi_conn, _connection_record) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def create_meta_engine(db_url: str | None = None) -> Engine:
    """创建元数据库 Engine；未传入时读取 META_DB_URL 或回退默认 SQLite。"""
    url = db_url or os.environ.get("META_DB_URL")
    if not url:
        storage_root = os.environ.get("STORAGE_ROOT", os.path.join(_BASE_DIR, "storage"))
        meta_path = os.environ.get("META_DB_PATH", os.path.join(storage_root, "meta", "app_meta.db"))
        os.makedirs(os.path.dirname(meta_path), exist_ok=True)
        url = f"sqlite:///{meta_path}"
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
        event.listen(engine, "connect", _enable_sqlite_fk)
        return engine

    # PostgreSQL / 远程关系型数据库：启用连接探活与有界连接池
    pool_size = int(os.environ.get("META_DB_POOL_SIZE", "10"))
    max_overflow = int(os.environ.get("META_DB_MAX_OVERFLOW", "20"))
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
    )


def _ensure_sqlite_columns(engine: Engine) -> None:
    """对已存在的 SQLite 元数据库执行幂等增量补列，避免破坏已有账号/对话数据。"""
    if engine.dialect.name != "sqlite":
        return
    additions = {
        "users": [
            ("display_name", "VARCHAR(64)"),
            ("email", "VARCHAR(128)"),
            ("token_version", "INTEGER NOT NULL DEFAULT 1"),
            ("last_login_at", "DATETIME"),
            ("updated_at", "DATETIME"),
        ],
        "conversations": [
            ("is_pinned", "BOOLEAN NOT NULL DEFAULT 0"),
            ("is_archived", "BOOLEAN NOT NULL DEFAULT 0"),
            ("summary_text", "TEXT"),
        ],
        "reports": [
            ("title", "VARCHAR(200) NOT NULL DEFAULT '分析报告'"),
        ],
    }
    with engine.begin() as conn:
        for table_name, cols in additions.items():
            existing = {
                row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info("{table_name}")').fetchall()
            }
            if not existing:
                continue
            for col_name, col_def in cols:
                if col_name not in existing:
                    conn.exec_driver_sql(f'ALTER TABLE "{table_name}" ADD COLUMN "{col_name}" {col_def}')


def _ensure_postgres_columns(engine: Engine) -> None:
    """对已存在的 PostgreSQL 元数据库执行幂等列宽升级（如 jobs.result_ref -> TEXT）。"""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        row = conn.exec_driver_sql(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_name = 'jobs' AND column_name = 'result_ref'"
        ).fetchone()
        if row and str(row[0]).lower() != "text":
            conn.exec_driver_sql("ALTER TABLE jobs ALTER COLUMN result_ref TYPE TEXT")


def init_meta_db(engine: Engine) -> None:
    """创建全部元数据表并补齐新增兼容列（幂等）。"""
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns(engine)
    _ensure_postgres_columns(engine)


class MetaDatabase:
    """轻量元数据库门面，便于在测试与服务端独立注入不同 db_url。"""

    def __init__(self, db_url: str | None = None) -> None:
        self.engine = create_meta_engine(db_url)
        self._session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        init_meta_db(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        db = self._session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def close(self) -> None:
        self.engine.dispose()

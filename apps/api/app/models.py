from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LifeRecord(Base):
    __tablename__ = "lives"
    __table_args__ = (
        CheckConstraint("status IN ('IDLE', 'ACTING', 'PAUSED', 'STOPPED')", name="ck_life_status"),
        CheckConstraint("execution_status IN ('idle', 'queued', 'running', 'paused', 'completed', 'failed', 'cancelled')", name="ck_life_execution_status"),
    )

    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="IDLE")
    autonomy_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_action: Mapped[str] = mapped_column(String(32), nullable=False, default="IDLE")
    execution_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    execution_status: Mapped[str] = mapped_column(String(16), nullable=False, default="idle")
    execution_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    execution_events: Mapped[list["ExecutionEvent"]] = relationship(
        back_populates="life", cascade="all, delete-orphan", order_by="ExecutionEvent.id"
    )
    memories: Mapped[list["MemoryRecord"]] = relationship(
        back_populates="life", cascade="all, delete-orphan", order_by="MemoryRecord.created_at"
    )


class ExecutionEvent(Base):
    __tablename__ = "execution_events"
    __table_args__ = (
        UniqueConstraint("entity_id", "execution_id", "revision", name="uq_execution_event_revision"),
        CheckConstraint("status IN ('queued', 'running', 'paused', 'completed', 'failed', 'cancelled')", name="ck_execution_event_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    life: Mapped[LifeRecord] = relationship(back_populates="execution_events")


class MemoryRecord(Base):
    __tablename__ = "memory_records"
    __table_args__ = (
        Index("ix_memory_entity_tier_created", "entity_id", "memory_tier", "created_at"),
        Index("ix_memory_entity_kind", "entity_id", "memory_type"),
        CheckConstraint("memory_type IN ('episodic', 'semantic', 'procedural', 'autobiographical')", name="ck_memory_type"),
        CheckConstraint("memory_tier IN ('working', 'short_term', 'long_term')", name="ck_memory_tier"),
        CheckConstraint("importance >= 0 AND importance <= 1", name="ck_memory_importance"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_confidence"),
        CheckConstraint("occurred_at IS NULL OR expires_at IS NULL OR expires_at > occurred_at", name="ck_memory_expiry_after_occurrence"),
    )

    memory_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(24), nullable=False)
    memory_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    source: Mapped[str] = mapped_column(String(128), nullable=False, default="user_or_agent")
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    context: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recall_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    life: Mapped[LifeRecord] = relationship(back_populates="memories")

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UserRecord(Base):
    __tablename__ = "users"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class LifeRecord(Base):
    __tablename__ = "lives"
    __table_args__ = (
        CheckConstraint("status IN ('IDLE', 'ACTING', 'PAUSED', 'STOPPED')", name="ck_life_status"),
        CheckConstraint("execution_status IN ('idle', 'queued', 'running', 'paused', 'completed', 'failed', 'cancelled')", name="ck_life_execution_status"),
    )

    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True, index=True)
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


class MemoryConsolidationCandidateRecord(Base):
    __tablename__ = "memory_consolidation_candidates"
    __table_args__ = (
        UniqueConstraint("entity_id", "fingerprint", name="uq_memory_candidate_entity_fingerprint"),
        CheckConstraint("evidence_count >= 2", name="ck_memory_candidate_evidence_count"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_candidate_confidence"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_memory_candidate_status"),
        Index("ix_memory_candidates_entity_status", "entity_id", "status"),
    )

    candidate_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_type: Mapped[str] = mapped_column(String(24), nullable=False, default="semantic")
    source_memory_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class GoalRecord(Base):
    __tablename__ = "goals"
    __table_args__ = (
        Index("ix_goals_entity_status_priority", "entity_id", "status", "priority"),
        CheckConstraint("priority >= 0 AND priority <= 1", name="ck_goal_priority"),
        CheckConstraint("progress >= 0 AND progress <= 1", name="ck_goal_progress"),
        CheckConstraint("status IN ('proposed', 'active', 'paused', 'completed', 'abandoned')", name="ck_goal_status"),
    )

    goal_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="user_directed")
    priority: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    context: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    life: Mapped[LifeRecord] = relationship()


class PlanRecord(Base):
    __tablename__ = "plans"
    __table_args__ = (
        Index("ix_plans_entity_status_created", "entity_id", "status", "created_at"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_plan_confidence"),
        CheckConstraint("status IN ('draft', 'awaiting_approval', 'approved', 'running', 'completed', 'failed', 'cancelled')", name="ck_plan_status"),
    )

    plan_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    goal_id: Mapped[str | None] = mapped_column(ForeignKey("goals.goal_id", ondelete="SET NULL"), nullable=True)
    source_proposal_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_proposals.proposal_id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    steps: Mapped[list["PlanStepRecord"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanStepRecord.ordinal"
    )


class PlanReviewRecord(Base):
    __tablename__ = "plan_reviews"
    __table_args__ = (
        UniqueConstraint("plan_id", name="uq_plan_review_once"),
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_plan_review_decision"),
        Index("ix_plan_reviews_entity_created", "entity_id", "created_at"),
    )

    review_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MhrActionRegistryRecord(Base):
    __tablename__ = "mhr_action_registries"
    __table_args__ = (
        UniqueConstraint("entity_id", "model_family", name="uq_mhr_registry_entity_model"),
        CheckConstraint("revision >= 1", name="ck_mhr_registry_revision"),
        Index("ix_mhr_registries_entity_updated", "entity_id", "updated_at"),
    )

    registry_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    model_family: Mapped[str] = mapped_column(String(256), nullable=False)
    document: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class MhrReviewerGrantRecord(Base):
    """受控授予的 MHR 映射审核权限；普通账户默认没有审核权限。"""
    __tablename__ = "mhr_reviewer_grants"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_reviewer_grant_status"),
        Index("ix_mhr_reviewer_grants_user_scope_status", "user_id", "model_family", "status"),
    )

    grant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    model_family: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    granted_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    grant_reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class MhrMappingReviewRecord(Base):
    """不可覆盖的映射审核版本；每次修订必须创建新记录。"""
    __tablename__ = "mhr_mapping_reviews"
    __table_args__ = (
        UniqueConstraint("entity_id", "model_family", "document_revision", name="uq_mhr_mapping_review_revision"),
        CheckConstraint("document_revision >= 1", name="ck_mhr_mapping_review_revision"),
        CheckConstraint("decision IN ('pending', 'approved', 'rejected', 'revoked')", name="ck_mhr_mapping_review_decision"),
        CheckConstraint("length(mapping_document_sha256) = 64", name="ck_mhr_mapping_review_document_sha"),
        CheckConstraint("length(source_model_sha256) = 64", name="ck_mhr_mapping_review_source_sha"),
        CheckConstraint("length(source_reference_pose_sha256) = 64", name="ck_mhr_mapping_review_reference_sha"),
        CheckConstraint("length(target_rig_sha256) = 64", name="ck_mhr_mapping_review_target_sha"),
        Index("ix_mhr_mapping_reviews_entity_model_created", "entity_id", "model_family", "created_at"),
        Index("ix_mhr_mapping_reviews_decision_created", "decision", "created_at"),
    )

    review_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    model_family: Mapped[str] = mapped_column(String(256), nullable=False)
    document_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    mapping_document_json: Mapped[str] = mapped_column(Text, nullable=False)
    mapping_document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source_model_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source_reference_pose_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    target_rig_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_revision: Mapped[str] = mapped_column(String(128), nullable=False)
    source_model_asset_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True)
    reference_pose_asset_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True)
    target_rig_asset_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True)
    metadata_asset_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True)
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MhrMappingReviewEventRecord(Base):
    """追加式审核事件；提交、批准、拒绝和撤销分别记录，不覆盖历史决定。"""
    __tablename__ = "mhr_mapping_review_events"
    __table_args__ = (
        UniqueConstraint("review_id", "event_sequence", name="uq_mhr_mapping_review_event_sequence"),
        CheckConstraint("event_sequence >= 1", name="ck_mhr_mapping_review_event_sequence"),
        CheckConstraint("event_type IN ('submitted', 'approved', 'rejected', 'revoked')", name="ck_mhr_mapping_review_event_type"),
        Index("ix_mhr_mapping_review_events_review_created", "review_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    review_id: Mapped[str] = mapped_column(ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=False)
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MhrReviewCredentialRecord(Base):
    """由服务端签名的映射审核凭证；签名载荷不可覆盖，只允许撤销状态变化。"""
    __tablename__ = "mhr_review_credentials"
    __table_args__ = (
        Index("ix_mhr_review_credentials_review_status", "review_id", "status"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_review_credential_status"),
        CheckConstraint("length(signature) = 43", name="ck_mhr_review_credential_signature"),
        Index("ix_mhr_review_credentials_entity_status", "entity_id", "status"),
    )
    credential_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    review_id: Mapped[str] = mapped_column(ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    signature: Mapped[str] = mapped_column(String(43), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlanExecutionRecord(Base):
    __tablename__ = "plan_executions"
    __table_args__ = (
        UniqueConstraint("plan_id", name="uq_plan_execution_once"),
        CheckConstraint("status IN ('running', 'completed', 'failed', 'cancelled')", name="ck_plan_execution_status"),
        CheckConstraint("revision >= 1", name="ck_plan_execution_revision"),
        Index("ix_plan_executions_entity_started", "entity_id", "started_at"),
    )

    execution_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    started_by: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    current_step_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlanStepRecord(Base):
    __tablename__ = "plan_steps"
    __table_args__ = (
        UniqueConstraint("plan_id", "ordinal", name="uq_plan_step_ordinal"),
        CheckConstraint("ordinal >= 0", name="ck_plan_step_ordinal"),
        CheckConstraint("status IN ('pending', 'ready', 'running', 'completed', 'failed', 'skipped', 'cancelled')", name="ck_plan_step_status"),
    )

    step_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[PlanRecord] = relationship(back_populates="steps")



class DriveStateRecord(Base):
    __tablename__ = "drive_states"
    __table_args__ = (
        CheckConstraint("energy_need >= 0 AND energy_need <= 1", name="ck_drive_energy_need"),
        CheckConstraint("social_need >= 0 AND social_need <= 1", name="ck_drive_social_need"),
        CheckConstraint("safety_need >= 0 AND safety_need <= 1", name="ck_drive_safety_need"),
        CheckConstraint("comfort_need >= 0 AND comfort_need <= 1", name="ck_drive_comfort_need"),
        CheckConstraint("curiosity_drive >= 0 AND curiosity_drive <= 1", name="ck_drive_curiosity"),
        CheckConstraint("competence_drive >= 0 AND competence_drive <= 1", name="ck_drive_competence"),
    )

    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), primary_key=True)
    energy_need: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    social_need: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    safety_need: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    comfort_need: Mapped[float] = mapped_column(Float, nullable=False, default=0.15)
    curiosity_drive: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    competence_drive: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class DriveEventRecord(Base):
    __tablename__ = "drive_events"
    __table_args__ = (
        UniqueConstraint("entity_id", "revision", name="uq_drive_event_revision"),
        CheckConstraint("revision >= 1", name="ck_drive_event_revision"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    changes: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class SimulationSessionRecord(Base):
    __tablename__ = "simulation_sessions"
    __table_args__ = (
        CheckConstraint("status IN ('created', 'running', 'paused', 'completed', 'aborted')", name="ck_simulation_session_status"),
        Index("ix_simulation_sessions_entity_created", "entity_id", "created_at"),
    )

    simulation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    scene_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="created")
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    world_state: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class WorldObjectRecord(Base):
    __tablename__ = "world_objects"
    __table_args__ = (
        Index("ix_world_objects_simulation_kind", "simulation_id", "kind"),
        CheckConstraint("kind IN ('agent', 'prop', 'hazard', 'location', 'resource')", name="ck_world_object_kind"),
        CheckConstraint("revision >= 1", name="ck_world_object_revision_positive"),
        CheckConstraint(
            "last_observation_confidence IS NULL OR (last_observation_confidence >= 0 AND last_observation_confidence <= 1)",
            name="ck_world_object_observation_confidence",
        ),
    )

    object_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    properties: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    position: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_observation_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WorldObservationRecord(Base):
    __tablename__ = "world_observations"
    __table_args__ = (
        Index("ix_world_observations_simulation_created", "simulation_id", "created_at"),
        Index("ix_world_observations_entity_type", "entity_id", "observation_type"),
        CheckConstraint("observation_type IN ('visual', 'proximity', 'collision', 'state_change', 'interaction', 'system')", name="ck_world_observation_type"),
        UniqueConstraint("simulation_id", "external_observation_id", name="uq_world_observation_external_id"),
    )

    observation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    subject_object_id: Mapped[str | None] = mapped_column(ForeignKey("world_objects.object_id", ondelete="SET NULL"), nullable=True)
    observation_type: Mapped[str] = mapped_column(String(24), nullable=False)
    external_observation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    world_update_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WorldObjectTrackRecord(Base):
    __tablename__ = "world_object_tracks"
    __table_args__ = (
        UniqueConstraint(
            "simulation_id", "source_id", "track_id",
            name="uq_world_track_source_identity",
        ),
        CheckConstraint(
            "status IN ('visible', 'occluded', 'lost')",
            name="ck_world_track_status",
        ),
        CheckConstraint("last_frame_sequence >= 1", name="ck_world_track_sequence_positive"),
        CheckConstraint("consecutive_misses >= 0", name="ck_world_track_misses_nonnegative"),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_world_track_confidence",
        ),
        Index("ix_world_object_tracks_simulation_status", "simulation_id", "status"),
    )

    track_record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    object_id: Mapped[str] = mapped_column(ForeignKey("world_objects.object_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    track_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    last_frame_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    last_event_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    consecutive_misses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class CameraSourceHeartbeatRecord(Base):
    __tablename__ = "camera_source_heartbeats"
    __table_args__ = (
        UniqueConstraint("simulation_id", "source_id", name="uq_camera_source_heartbeat"),
        Index("ix_camera_source_heartbeats_entity_simulation", "entity_id", "simulation_id"),
    )

    heartbeat_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pending_sync_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    pending_server_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pending_server_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    clock_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    clock_round_trip_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    clock_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class CameraCalibrationRecord(Base):
    __tablename__ = "camera_calibrations"
    __table_args__ = (
        UniqueConstraint("simulation_id", "source_id", name="uq_camera_calibration_source"),
        CheckConstraint("revision >= 1", name="ck_camera_calibration_revision_positive"),
        CheckConstraint("image_width >= 1 AND image_height >= 1", name="ck_camera_calibration_image_size_positive"),
        CheckConstraint("distortion_model IN ('none', 'brown_conrady')", name="ck_camera_calibration_distortion_model"),
        CheckConstraint("calibration_status = 'geometry_validated_unverified'", name="ck_camera_calibration_status"),
        Index("ix_camera_calibrations_entity_simulation", "entity_id", "simulation_id"),
    )
    camera_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    image_width: Mapped[int] = mapped_column(Integer, nullable=False)
    image_height: Mapped[int] = mapped_column(Integer, nullable=False)
    intrinsics: Mapped[dict] = mapped_column(JSON, nullable=False)
    camera_to_world: Mapped[list] = mapped_column(JSON, nullable=False)
    distortion_model: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    distortion_coefficients: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    calibration_status: Mapped[str] = mapped_column(String(40), nullable=False, default="geometry_validated_unverified")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class SimulationTickRecord(Base):
    __tablename__ = "simulation_ticks"
    __table_args__ = (
        UniqueConstraint("simulation_id", "tick_index", name="uq_simulation_tick_index"),
        CheckConstraint("tick_index >= 1", name="ck_simulation_tick_index"),
        CheckConstraint("delta_seconds > 0 AND delta_seconds <= 1", name="ck_simulation_tick_delta"),
        Index("ix_simulation_ticks_simulation_created", "simulation_id", "created_at"),
    )

    tick_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    tick_index: Mapped[int] = mapped_column(Integer, nullable=False)
    delta_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    object_updates: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    collisions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BodyRigRecord(Base):
    __tablename__ = "body_rigs"
    __table_args__ = (
        UniqueConstraint("simulation_id", "object_id", name="uq_body_rig_simulation_object"),
        CheckConstraint("joint_count >= 1 AND joint_count <= 512", name="ck_body_rig_joint_count"),
        CheckConstraint("(mapping_review_id IS NULL AND mapping_credential_id IS NULL AND target_rig_asset_id IS NULL AND target_rig_asset_sha256 IS NULL AND mapping_document_sha256 IS NULL AND rig_definition_sha256 IS NULL) OR (mapping_review_id IS NOT NULL AND mapping_credential_id IS NOT NULL AND target_rig_asset_id IS NOT NULL AND length(target_rig_asset_sha256) = 64 AND length(mapping_document_sha256) = 64 AND length(rig_definition_sha256) = 64)", name="ck_body_rig_mhr_review_binding_all_or_none"),
        Index("ix_body_rigs_entity_created", "entity_id", "created_at"),
    )

    rig_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    object_id: Mapped[str] = mapped_column(ForeignKey("world_objects.object_id", ondelete="CASCADE"), nullable=False)
    rig_format: Mapped[str] = mapped_column(String(32), nullable=False)
    joint_count: Mapped[int] = mapped_column(Integer, nullable=False)
    hierarchy: Mapped[list] = mapped_column(JSON, nullable=False)
    rest_pose: Mapped[list] = mapped_column(JSON, nullable=False)
    joint_limits: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    mapping_review_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=True)
    mapping_credential_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_review_credentials.credential_id", ondelete="RESTRICT"), nullable=True)
    target_rig_asset_id: Mapped[str | None] = mapped_column(ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True)
    target_rig_asset_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mapping_document_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rig_definition_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class MhrTrustedAssetRecord(Base):
    """MHR 可信资产不可变内容版本的登记元数据；文件字节存放在内容寻址存储中。"""
    __tablename__ = "mhr_trusted_assets"
    __table_args__ = (
        UniqueConstraint("entity_id", "asset_kind", "revision", name="uq_mhr_trusted_asset_revision"),
        UniqueConstraint("entity_id", "asset_kind", "sha256", name="uq_mhr_trusted_asset_digest"),
        CheckConstraint("asset_kind IN ('source_model', 'reference_pose', 'target_rig', 'metadata')", name="ck_mhr_trusted_asset_kind"),
        CheckConstraint("status IN ('active', 'superseded', 'revoked')", name="ck_mhr_trusted_asset_status"),
        CheckConstraint("revision >= 1", name="ck_mhr_trusted_asset_revision"),
        CheckConstraint("byte_size > 0 AND byte_size <= 104857600", name="ck_mhr_trusted_asset_size"),
        CheckConstraint("length(sha256) = 64", name="ck_mhr_trusted_asset_sha256"),
        Index("ix_mhr_trusted_assets_entity_kind_status", "entity_id", "asset_kind", "status"),
    )

    asset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    asset_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BodyPoseRecord(Base):
    __tablename__ = "body_poses"
    __table_args__ = (
        UniqueConstraint("rig_id", "revision", name="uq_body_pose_rig_revision"),
        CheckConstraint("revision >= 1", name="ck_body_pose_revision"),
        Index("ix_body_poses_entity_created", "entity_id", "created_at"),
    )

    pose_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_rotations: Mapped[dict] = mapped_column(JSON, nullable=False)
    root_position_m: Mapped[list | None] = mapped_column(JSON, nullable=True)
    applied_local_transforms: Mapped[list] = mapped_column(JSON, nullable=False)
    global_transforms: Mapped[list] = mapped_column(JSON, nullable=False)
    limit_hits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class SimulationEventRecord(Base):
    __tablename__ = "simulation_events"
    __table_args__ = (
        UniqueConstraint("simulation_id", "external_event_id", name="uq_simulation_event_external_id"),
        Index("ix_simulation_events_entity_created", "entity_id", "created_at"),
        CheckConstraint("event_type IN ('rest_completed', 'social_interaction_positive', 'social_interaction_negative', 'hazard_detected', 'hazard_resolved', 'exploration_completed', 'learning_completed', 'task_failed', 'goal_step_completed')", name="ck_simulation_event_type"),
        CheckConstraint("status IN ('recorded', 'processed', 'rejected')", name="ck_simulation_event_status"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    external_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    observation_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="recorded")
    feedback_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExperienceFeedbackRecord(Base):
    __tablename__ = "experience_feedback_events"
    __table_args__ = (
        UniqueConstraint("entity_id", "external_event_id", name="uq_experience_feedback_external_event"),
        Index("ix_experience_feedback_entity_created", "entity_id", "created_at"),
        CheckConstraint("source = 'simulation'", name="ck_experience_feedback_source"),
        CheckConstraint("event_type IN ('rest_completed', 'social_interaction_positive', 'social_interaction_negative', 'hazard_detected', 'hazard_resolved', 'exploration_completed', 'learning_completed', 'task_failed', 'goal_step_completed')", name="ck_experience_feedback_event_type"),
    )

    feedback_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    external_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")
    goal_id: Mapped[str | None] = mapped_column(ForeignKey("goals.goal_id", ondelete="SET NULL"), nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    drive_before: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    drive_after: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    goal_progress_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_progress_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_progress_delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    rules_applied: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AgentCycleRecord(Base):
    __tablename__ = "agent_cycles"
    __table_args__ = (
        Index("ix_agent_cycles_entity_created", "entity_id", "started_at"),
        CheckConstraint("status IN ('running', 'completed', 'failed')", name="ck_agent_cycle_status"),
    )

    cycle_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    context_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    observations: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    outcome: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    proposals: Mapped[list["AgentProposalRecord"]] = relationship(
        back_populates="cycle", cascade="all, delete-orphan", order_by="AgentProposalRecord.ordinal"
    )


class AgentProposalRecord(Base):
    __tablename__ = "agent_proposals"
    __table_args__ = (
        UniqueConstraint("cycle_id", "ordinal", name="uq_agent_proposal_cycle_ordinal"),
        CheckConstraint("ordinal >= 0", name="ck_agent_proposal_ordinal"),
        CheckConstraint("status IN ('completed', 'failed')", name="ck_agent_proposal_status"),
        CheckConstraint("review_status IN ('pending', 'approved', 'rejected', 'not_applicable')", name="ck_agent_proposal_review_status"),
        Index("ix_agent_proposals_entity_review", "entity_id", "review_status"),
    )

    proposal_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    cycle_id: Mapped[str] = mapped_column(ForeignKey("agent_cycles.cycle_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="completed")
    provider: Mapped[str | None] = mapped_column(String(128), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    proposal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_pose_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    post_balance_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stability_margin_after_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    balance_improved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    evaluation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    cycle: Mapped[AgentCycleRecord] = relationship(back_populates="proposals")


class AgentProposalReviewRecord(Base):
    __tablename__ = "agent_proposal_reviews"
    __table_args__ = (
        UniqueConstraint("proposal_id", name="uq_agent_proposal_review_once"),
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_agent_proposal_review_decision"),
        Index("ix_agent_proposal_reviews_entity_created", "entity_id", "created_at"),
    )

    review_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(ForeignKey("agent_proposals.proposal_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MemoryCandidateDecisionRecord(Base):
    __tablename__ = "memory_candidate_decisions"
    __table_args__ = (
        UniqueConstraint("candidate_id", name="uq_memory_candidate_decision_once"),
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_memory_candidate_decision"),
        Index("ix_memory_candidate_decisions_entity_created", "entity_id", "created_at"),
    )

    decision_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_memory_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MemoryEmbeddingRecord(Base):
    __tablename__ = "memory_embeddings"
    __table_args__ = (
        UniqueConstraint("memory_id", "provider", "model", name="uq_memory_embedding_provider_model"),
        CheckConstraint("dimensions > 0 AND dimensions <= 4096", name="ck_memory_embedding_dimensions"),
        Index("ix_memory_embeddings_entity_provider_model", "entity_id", "provider", "model"),
    )

    embedding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    memory_id: Mapped[str] = mapped_column(ForeignKey("memory_records.memory_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class UserSessionRecord(Base):
    __tablename__ = "user_sessions"
    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class MuscleProfileRecord(Base):
    __tablename__ = "muscle_profiles"
    __table_args__ = (
        UniqueConstraint("rig_id", "name", name="uq_muscle_profile_rig_name"),
        CheckConstraint("moment_arm_mode IN ('fixed', 'geometric')", name="ck_muscle_moment_arm_mode"),
        CheckConstraint("max_isometric_force_n > 0 AND max_isometric_force_n <= 10000", name="ck_muscle_force"),
        CheckConstraint("optimal_fiber_length_m > 0 AND optimal_fiber_length_m <= 1", name="ck_muscle_fiber_length"),
        CheckConstraint("tendon_slack_length_m >= 0 AND tendon_slack_length_m <= 2", name="ck_muscle_tendon_length"),
        CheckConstraint("pennation_angle_rad >= 0 AND pennation_angle_rad < 1.5", name="ck_muscle_pennation"),
        CheckConstraint("moment_arm_m >= 0.001 AND moment_arm_m <= 0.2", name="ck_muscle_moment_arm"),
        CheckConstraint("parameter_source_type IN ('assumed', 'literature', 'measured')", name="ck_muscle_source_type"),
        CheckConstraint("calibration_status IN ('not_calibrated', 'pending_review')", name="ck_muscle_calibration_status"),
        Index("ix_muscle_profiles_entity_rig", "entity_id", "rig_id"),
    )

    muscle_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    origin_joint: Mapped[str] = mapped_column(String(120), nullable=False)
    insertion_joint: Mapped[str] = mapped_column(String(120), nullable=False)
    target_joint: Mapped[str] = mapped_column(String(120), nullable=False)
    torque_axis_xyz: Mapped[list] = mapped_column(JSON, nullable=False)
    origin_offset_m: Mapped[list] = mapped_column(JSON, nullable=False)
    insertion_offset_m: Mapped[list] = mapped_column(JSON, nullable=False)
    via_points: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    joint_contributions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    max_isometric_force_n: Mapped[float] = mapped_column(Float, nullable=False)
    optimal_fiber_length_m: Mapped[float] = mapped_column(Float, nullable=False)
    tendon_slack_length_m: Mapped[float] = mapped_column(Float, nullable=False)
    pennation_angle_rad: Mapped[float] = mapped_column(Float, nullable=False)
    moment_arm_m: Mapped[float] = mapped_column(Float, nullable=False)
    moment_arm_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="fixed")
    activation_tau_s: Mapped[float] = mapped_column(Float, nullable=False)
    parameter_source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="assumed")
    parameter_source_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    parameter_source_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    parameter_source_locator: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    parameter_source_license: Mapped[str | None] = mapped_column(String(240), nullable=True)
    parameter_source_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_calibrated")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleParameterReviewRecord(Base):
    """追加式审核事件；所有者初审不能授予独立校准或真实动作许可。"""
    __tablename__ = "muscle_parameter_review_events"
    __table_args__ = (
        CheckConstraint("decision IN ('accept_for_external_validation', 'reject')", name="ck_muscle_review_decision"),
        CheckConstraint("review_scope = 'owner_screening_only'", name="ck_muscle_review_scope"),
        UniqueConstraint("muscle_id", "idempotency_key", name="uq_muscle_review_idempotency"),
        Index("ix_muscle_reviews_entity_created", "entity_id", "created_at"),
    )

    review_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    muscle_id: Mapped[str] = mapped_column(ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parameter_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(40), nullable=False)
    review_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="owner_screening_only")
    note: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleParameterCalibrationRecord(Base):
    """独立审核肌肉参数来源的追加记录；来源审阅不等同生物力学验证。"""
    __tablename__ = "muscle_parameter_calibration_reviews"
    __table_args__ = (
        UniqueConstraint("muscle_id", "idempotency_key", name="uq_muscle_calibration_idempotency"),
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_muscle_calibration_decision"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_muscle_calibration_status"),
        CheckConstraint("validation_level = 'source_review_only'", name="ck_muscle_calibration_validation_level"),
        CheckConstraint("review_scope = 'independent_source_review_only'", name="ck_muscle_calibration_review_scope"),
        CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by IS NULL AND revocation_reason IS NULL) "
            "OR (status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by IS NOT NULL "
            "AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) >= 8)",
            name="ck_muscle_calibration_revocation_shape",
        ),
        Index("ix_muscle_calibration_entity_muscle_status", "entity_id", "muscle_id", "status"),
        Index(
            "uq_muscle_calibration_active_approved_snapshot",
            "entity_id", "muscle_id", "parameter_snapshot_sha256",
            unique=True,
            sqlite_where=text("status = 'active' AND decision = 'approved'"),
            postgresql_where=text("status = 'active' AND decision = 'approved'"),
        ),
    )

    calibration_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    muscle_id: Mapped[str] = mapped_column(ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    parameter_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    parameter_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_manifest: Mapped[dict] = mapped_column(JSON, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_attestation: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    validation_level: Mapped[str] = mapped_column(String(32), nullable=False, default="source_review_only")
    review_scope: Mapped[str] = mapped_column(String(40), nullable=False, default="independent_source_review_only")
    note: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class MuscleActivationFrameRecord(Base):
    __tablename__ = "muscle_activation_frames"
    __table_args__ = (
        UniqueConstraint("muscle_id", "revision", name="uq_muscle_frame_revision"),
        CheckConstraint("revision >= 1", name="ck_muscle_frame_revision"),
        CheckConstraint("activation >= 0 AND activation <= 1", name="ck_muscle_frame_activation"),
        CheckConstraint("excitation >= 0 AND excitation <= 1", name="ck_muscle_frame_excitation"),
        Index("ix_muscle_frames_entity_created", "entity_id", "created_at"),
    )

    frame_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    muscle_id: Mapped[str] = mapped_column(ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    body_pose_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    excitation: Mapped[float] = mapped_column(Float, nullable=False)
    activation: Mapped[float] = mapped_column(Float, nullable=False)
    musculotendon_length_m: Mapped[float] = mapped_column(Float, nullable=False)
    normalized_fiber_length: Mapped[float] = mapped_column(Float, nullable=False)
    fiber_velocity_m_s: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    force_length_factor: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    force_velocity_factor: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    force_n: Mapped[float] = mapped_column(Float, nullable=False)
    torque_nm: Mapped[float] = mapped_column(Float, nullable=False)
    joint_torque_vectors_nm: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class JointDynamicsProfileRecord(Base):
    __tablename__ = "joint_dynamics_profiles"
    __table_args__ = (
        UniqueConstraint("rig_id", "joint_name", name="uq_joint_dynamics_rig_joint"),
        Index("ix_joint_dynamics_profiles_entity_rig", "entity_id", "rig_id"),
    )

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    joint_name: Mapped[str] = mapped_column(String(120), nullable=False)
    inertia_kg_m2: Mapped[list] = mapped_column(JSON, nullable=False)
    damping_nm_s_rad: Mapped[list] = mapped_column(JSON, nullable=False)
    max_torque_nm: Mapped[list] = mapped_column(JSON, nullable=False)
    max_speed_rad_s: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class JointDynamicsFrameRecord(Base):
    __tablename__ = "joint_dynamics_frames"
    __table_args__ = (
        UniqueConstraint("profile_id", "revision", name="uq_joint_dynamics_frame_revision"),
        CheckConstraint("revision >= 1", name="ck_joint_dynamics_frame_revision"),
        Index("ix_joint_dynamics_frames_entity_created", "entity_id", "created_at"),
    )

    frame_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("joint_dynamics_profiles.profile_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_torque_nm: Mapped[list] = mapped_column(JSON, nullable=False)
    angle_xyz_rad: Mapped[list] = mapped_column(JSON, nullable=False)
    angular_velocity_xyz_rad_s: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class RigidBodyProfileRecord(Base):
    __tablename__ = "rigid_body_profiles"
    __table_args__ = (
        UniqueConstraint("rig_id", name="uq_rigid_body_profile_rig"),
        CheckConstraint("mass_kg > 0 AND mass_kg <= 10000", name="ck_rigid_body_mass"),
        CheckConstraint("collision_radius_m > 0 AND collision_radius_m <= 10", name="ck_rigid_body_radius"),
        CheckConstraint("restitution >= 0 AND restitution <= 1", name="ck_rigid_body_restitution"),
        CheckConstraint("friction >= 0 AND friction <= 2", name="ck_rigid_body_friction"),
        Index("ix_rigid_body_profiles_entity_sim", "entity_id", "simulation_id"),
    )

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    mass_kg: Mapped[float] = mapped_column(Float, nullable=False)
    collision_radius_m: Mapped[float] = mapped_column(Float, nullable=False)
    restitution: Mapped[float] = mapped_column(Float, nullable=False)
    friction: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class RigidBodyFrameRecord(Base):
    __tablename__ = "rigid_body_frames"
    __table_args__ = (
        UniqueConstraint("profile_id", "revision", name="uq_rigid_body_frame_revision"),
        CheckConstraint("revision >= 1", name="ck_rigid_body_frame_revision"),
        Index("ix_rigid_body_frames_entity_created", "entity_id", "created_at"),
    )

    frame_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("rigid_body_profiles.profile_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    position_xyz_m: Mapped[list] = mapped_column(JSON, nullable=False)
    velocity_xyz_m_s: Mapped[list] = mapped_column(JSON, nullable=False)
    acceleration_xyz_m_s2: Mapped[list] = mapped_column(JSON, nullable=False)
    contact_ground: Mapped[bool] = mapped_column(Boolean, nullable=False)
    normal_impulse_ns: Mapped[float] = mapped_column(Float, nullable=False)
    friction_impulse_ns: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class BodyBalanceProfileRecord(Base):
    __tablename__ = "body_balance_profiles"
    __table_args__ = (
        UniqueConstraint("rig_id", name="uq_body_balance_profile_rig"),
        CheckConstraint("contact_tolerance_m >= 0 AND contact_tolerance_m <= 0.5", name="ck_balance_contact_tolerance"),
        CheckConstraint("support_radius_m > 0 AND support_radius_m <= 2", name="ck_balance_support_radius"),
        Index("ix_body_balance_profiles_entity_sim", "entity_id", "simulation_id"),
    )

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    segments: Mapped[list] = mapped_column(JSON, nullable=False)
    support_joint_names: Mapped[list] = mapped_column(JSON, nullable=False)
    contact_tolerance_m: Mapped[float] = mapped_column(Float, nullable=False)
    support_radius_m: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BodyBalanceFrameRecord(Base):
    __tablename__ = "body_balance_frames"
    __table_args__ = (
        UniqueConstraint("profile_id", "revision", name="uq_body_balance_frame_revision"),
        CheckConstraint("revision >= 1", name="ck_body_balance_frame_revision"),
        Index("ix_body_balance_frames_entity_created", "entity_id", "created_at"),
    )

    frame_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("body_balance_profiles.profile_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    pose_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    total_mass_kg: Mapped[float] = mapped_column(Float, nullable=False)
    center_of_mass_xyz_m: Mapped[list] = mapped_column(JSON, nullable=False)
    support_contacts: Mapped[list] = mapped_column(JSON, nullable=False)
    support_hull_xz_m: Mapped[list] = mapped_column(JSON, nullable=False)
    stability_margin_m: Mapped[float] = mapped_column(Float, nullable=False)
    stable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class BalanceControlProposalRecord(Base):
    __tablename__ = "balance_control_proposals"
    __table_args__ = (
        UniqueConstraint("profile_id", "revision", name="uq_balance_control_proposal_revision"),
        CheckConstraint("revision >= 1", name="ck_balance_control_proposal_revision"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'executed')", name="ck_balance_control_proposal_status"),
        Index("ix_balance_control_proposals_entity_status", "entity_id", "status"),
    )

    proposal_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("body_balance_profiles.profile_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_balance_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_pose_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    control_joint_name: Mapped[str] = mapped_column(String(120), nullable=False)
    requested_rotation_xyzw: Mapped[list] = mapped_column(JSON, nullable=False)
    correction_rad_xyz: Mapped[list] = mapped_column(JSON, nullable=False)
    stability_margin_before_m: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_pose_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    post_balance_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stability_margin_after_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    balance_improved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    evaluation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BodyActionPlanRecord(Base):
    __tablename__ = "body_action_plans"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'executed', 'blocked', 'running', 'paused', 'cancelled', 'failed')", name="ck_body_action_plan_status"),
        CheckConstraint("source_pose_revision >= 0", name="ck_body_action_plan_pose_revision"),
        CheckConstraint("execution_step >= 0 AND execution_step <= 20", name="ck_body_action_plan_execution_step"),
        UniqueConstraint("entity_id", "plan_sha256", name="uq_body_action_plan_hash"),
        Index("ix_body_action_plans_entity_status", "entity_id", "status"),
        Index("ix_body_action_plans_goal_status", "goal_id", "status"),
    )

    plan_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False)
    goal_id: Mapped[str | None] = mapped_column(ForeignKey("goals.goal_id", ondelete="SET NULL"), nullable=True)
    source_pose_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    plan: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resulting_pose_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    execution_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    safety_review: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    execution_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class BodyActionExperienceCandidateRecord(Base):
    """Owner-reviewable failure-derived learning candidate; never auto-promoted to memory."""

    __tablename__ = "body_action_experience_candidates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected', 'archived')",
            name="ck_body_action_experience_candidate_status",
        ),
        CheckConstraint("failed_step >= 1", name="ck_body_action_experience_candidate_failed_step"),
        UniqueConstraint("entity_id", "candidate_sha256", name="uq_body_action_experience_candidate_hash"),
        UniqueConstraint("plan_id", name="uq_body_action_experience_candidate_plan"),
        Index("ix_body_action_experience_candidates_entity_status", "entity_id", "status"),
        Index("ix_body_action_experience_candidates_created", "entity_id", "created_at"),
    )

    candidate_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("body_action_plans.plan_id", ondelete="CASCADE"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False)
    parent_plan_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_checkpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    failed_step: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending_review")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promoted_memory_id: Mapped[str | None] = mapped_column(
        ForeignKey("memory_records.memory_id", ondelete="SET NULL", name="fk_body_action_experience_candidate_promoted_memory"), nullable=True, unique=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class MhrRuntimeAuditEventRecord(Base):
    """Runtime 生命周期审计事件；服务层只追加，不提供编辑/删除操作。"""

    __tablename__ = "mhr_runtime_audit_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('admin_operator', 'system_provisioner')",
            name="ck_mhr_runtime_audit_actor_type",
        ),
        CheckConstraint(
            "action IN ('principal_registered', 'principal_revoked', 'key_registered', 'key_revoked')",
            name="ck_mhr_runtime_audit_action",
        ),
        Index("ix_mhr_runtime_audit_runtime_created", "runtime_id", "created_at"),
        Index("ix_mhr_runtime_audit_actor_created", "actor_type", "actor_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    runtime_id: Mapped[str] = mapped_column(
        ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"),
        nullable=False,
    )
    key_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MhrRuntimePrincipalRecord(Base):
    """绑定到单一 Life / Simulation / Rig 的 Runtime 服务主体。"""

    __tablename__ = "mhr_runtime_principals"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_runtime_principal_status"),
        Index("ix_mhr_runtime_principals_scope_status", "entity_id", "simulation_id", "rig_id", "status"),
    )

    runtime_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulation_sessions.simulation_id", ondelete="RESTRICT"), nullable=False)
    rig_id: Mapped[str] = mapped_column(ForeignKey("body_rigs.rig_id", ondelete="RESTRICT"), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class MhrRuntimeKeyRecord(Base):
    """Runtime 密钥版本元数据；不保存可用于签名的明文密钥。"""

    __tablename__ = "mhr_runtime_keys"
    __table_args__ = (
        UniqueConstraint("runtime_id", "key_id", name="uq_mhr_runtime_key_version"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_runtime_key_status"),
        CheckConstraint("length(secret_fingerprint) = 64", name="ck_mhr_runtime_key_fingerprint"),
        Index("ix_mhr_runtime_keys_runtime_status", "runtime_id", "status"),
    )

    key_record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    runtime_id: Mapped[str] = mapped_column(ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"), nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MhrRuntimeNonceRecord(Base):
    """已消费 Runtime nonce；唯一约束承担多 worker / 并发请求防重放。"""

    __tablename__ = "mhr_runtime_nonces"
    __table_args__ = (
        UniqueConstraint("runtime_id", "nonce", name="uq_mhr_runtime_nonce_once"),
        CheckConstraint("length(nonce) >= 22", name="ck_mhr_runtime_nonce_length"),
        CheckConstraint("expires_at > created_at", name="ck_mhr_runtime_nonce_expiry"),
        Index("ix_mhr_runtime_nonces_expiry", "expires_at"),
        Index("ix_mhr_runtime_nonces_runtime_created", "runtime_id", "created_at"),
    )

    nonce_record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    runtime_id: Mapped[str] = mapped_column(ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"), nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MuscleExperimentalDatasetRecord(Base):
    """实验数据来源登记；来源审阅与生物力学验证分离。"""
    __tablename__ = "muscle_experimental_datasets"
    __table_args__ = (
        CheckConstraint("license_review_status IN ('pending', 'approved', 'restricted', 'rejected')", name="ck_muscle_dataset_license_review_status"),
        CheckConstraint("privacy_review_status IN ('pending', 'approved', 'restricted', 'rejected')", name="ck_muscle_dataset_privacy_review_status"),
        CheckConstraint("status IN ('draft', 'source_reviewed', 'available', 'restricted', 'withdrawn')", name="ck_muscle_dataset_status"),
        CheckConstraint("length(manifest_sha256) = 64", name="ck_muscle_dataset_manifest_sha256"),
        Index("ix_muscle_dataset_entity_status", "entity_id", "status"),
        Index("ix_muscle_dataset_doi", "source_doi"),
    )

    dataset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    source_title: Mapped[str] = mapped_column(String(512), nullable=False)
    source_authors: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_doi: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_version: Mapped[str] = mapped_column(String(128), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    license_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    license_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    license_review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    ethics_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    consent_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    privacy_review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    dataset_scope: Mapped[str] = mapped_column(Text, nullable=False)
    target_muscles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    measurement_modalities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class MuscleExperimentalDataFileRecord(Base):
    """实验数据文件目录；对象不可覆盖，状态变化不改写文件身份。"""
    __tablename__ = "muscle_experimental_data_files"
    __table_args__ = (
        CheckConstraint("file_role IN ('raw_measurement', 'protocol', 'calibration', 'metadata', 'processed_derivative', 'analysis_code')", name="ck_muscle_data_file_role"),
        CheckConstraint("status IN ('active', 'superseded', 'restricted', 'revoked')", name="ck_muscle_data_file_status"),
        CheckConstraint("byte_length > 0", name="ck_muscle_data_file_byte_length"),
        CheckConstraint("length(sha256) = 64", name="ck_muscle_data_file_sha256"),
        Index("ix_muscle_data_file_dataset_status", "dataset_id", "status"),
        Index("ix_muscle_data_file_sha256", "sha256"),
    )

    file_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ingested_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_role: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_length: Mapped[int] = mapped_column(BigInteger, nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_encoding: Mapped[str | None] = mapped_column(String(64), nullable=True)
    derived_from_file_id: Mapped[str | None] = mapped_column(ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True)
    processing_code_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    processing_parameters_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleExperimentalDataAccessEventRecord(Base):
    """实验数据访问审计事件；记录成功操作，不保存文件内容或凭据。"""
    __tablename__ = "muscle_experimental_data_access_events"
    __table_args__ = (
        CheckConstraint(
            "action IN ('file_uploaded', 'file_listed', 'file_downloaded')",
            name="ck_muscle_data_access_action",
        ),
        Index("ix_muscle_data_access_dataset_created", "dataset_id", "created_at"),
        Index("ix_muscle_data_access_actor_created", "actor_user_id", "created_at"),
        Index("ix_muscle_data_access_file_created", "file_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    byte_length: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleExperimentProtocolRecord(Base):
    """不可变实验条件记录；只保存匿名化研究编号，不保存直接身份信息。"""
    __tablename__ = "muscle_experiment_protocols"
    __table_args__ = (
        CheckConstraint("measurement_kind IN ('direct_measurement', 'researcher_estimate', 'model_derived')", name="ck_muscle_protocol_measurement_kind"),
        CheckConstraint("status IN ('draft', 'reviewed', 'restricted', 'withdrawn')", name="ck_muscle_protocol_status"),
        CheckConstraint("sampling_rate_hz IS NULL OR sampling_rate_hz > 0", name="ck_muscle_protocol_sampling_rate"),
        CheckConstraint("mvc_percent IS NULL OR (mvc_percent >= 0 AND mvc_percent <= 100)", name="ck_muscle_protocol_mvc_percent"),
        Index("ix_muscle_protocol_dataset_muscle", "dataset_id", "target_muscle"),
        Index("ix_muscle_protocol_entity_status", "entity_id", "status"),
    )

    protocol_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    pseudonymous_subject_code: Mapped[str] = mapped_column(String(128), nullable=False)
    target_muscle: Mapped[str] = mapped_column(String(128), nullable=False)
    task_type: Mapped[str] = mapped_column(String(128), nullable=False)
    measurement_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    device_name: Mapped[str] = mapped_column(String(255), nullable=False)
    device_configuration_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    calibration_file_id: Mapped[str | None] = mapped_column(ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True)
    sampling_rate_hz: Mapped[float | None] = mapped_column(Float, nullable=True)
    posture_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    joint_angles_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    external_load_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    external_load_unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mvc_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_sync_method: Mapped[str | None] = mapped_column(String(255), nullable=True)
    units_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    processing_steps_json: Mapped[list] = mapped_column(JSON, nullable=False)
    missing_data_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    exclusion_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    measurement_uncertainty_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleParameterValidationRecord(Base):
    """绑定固定参数快照、实验协议、分析环境和适用范围的验证记录。"""
    __tablename__ = "muscle_parameter_validations"
    __table_args__ = (
        CheckConstraint("length(parameter_snapshot_sha256) = 64", name="ck_muscle_validation_parameter_sha256"),
        CheckConstraint("length(dependency_lock_sha256) = 64", name="ck_muscle_validation_dependency_sha256"),
        CheckConstraint("status IN ('not_evaluated', 'insufficient_data', 'passed_for_scope', 'failed', 'superseded', 'revoked')", name="ck_muscle_validation_status"),
        CheckConstraint("reviewer_user_id IS NULL OR reviewer_user_id <> validator_user_id", name="ck_muscle_validation_independent_reviewer"),
        Index("ix_muscle_validation_entity_status", "entity_id", "status"),
        Index("ix_muscle_validation_muscle_snapshot", "muscle_id", "parameter_snapshot_sha256"),
        Index("ix_muscle_validation_dataset_protocol", "dataset_id", "protocol_id"),
    )

    validation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False)
    protocol_id: Mapped[str] = mapped_column(ForeignKey("muscle_experiment_protocols.protocol_id", ondelete="RESTRICT"), nullable=False)
    muscle_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parameter_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    analysis_code_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    dependency_lock_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    split_rule_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    target_metrics_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    statistics_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    uncertainty_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    acceptance_thresholds_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    scope_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    validator_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    reviewer_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_evaluated")
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MuscleParameterValidationFileRecord(Base):
    """验证记录与不可变实验文件之间的证据关联。"""
    __tablename__ = "muscle_parameter_validation_files"
    __table_args__ = (
        CheckConstraint("evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration', 'analysis_code', 'dependency_lock')", name="ck_muscle_validation_file_role"),
        Index("ix_muscle_validation_files_file", "file_id"),
    )

    validation_id: Mapped[str] = mapped_column(ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), primary_key=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), primary_key=True)
    evidence_role: Mapped[str] = mapped_column(String(24), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class MuscleParameterValidationAuditEventRecord(Base):
    """肌肉参数验证审核与撤销事件；只追加，不允许修改或删除。"""
    __tablename__ = "muscle_parameter_validation_audit_events"
    __table_args__ = (
        CheckConstraint("event_type IN ('decision', 'revoked')", name="ck_muscle_validation_audit_event_type"),
        CheckConstraint("length(evidence_manifest_sha256) = 64", name="ck_muscle_validation_audit_evidence_sha256"),
        Index("ix_muscle_validation_audit_validation_created", "validation_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    validation_id: Mapped[str] = mapped_column(ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str] = mapped_column(String(24), nullable=False)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)



class MuscleParameterAnalysisRunRecord(Base):
    """固定输入清单的分析运行准备记录；当前状态仅允许 prepared。"""
    __tablename__ = "muscle_parameter_analysis_runs"
    __table_args__ = (
        CheckConstraint("status = 'prepared'", name="ck_muscle_analysis_run_status"),
        CheckConstraint("length(input_manifest_sha256) = 64", name="ck_muscle_analysis_run_manifest_sha256"),
        CheckConstraint("length(dependency_lock_sha256) = 64", name="ck_muscle_analysis_run_lock_sha256"),
        CheckConstraint("length(analysis_code_commit) IN (40, 64)", name="ck_muscle_analysis_run_commit_length"),
        Index("ix_muscle_analysis_runs_validation_created", "validation_id", "created_at"),
        Index("ix_muscle_analysis_runs_owner_created", "owner_user_id", "created_at"),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False)
    validation_id: Mapped[str] = mapped_column(ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="prepared")
    manifest_schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    input_manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    input_manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    analysis_code_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    dependency_lock_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleParameterAnalysisRunArtifactRecord(Base):
    """分析运行的不可变结果产物目录；文件字节存放在内容寻址对象存储。"""
    __tablename__ = "muscle_parameter_analysis_run_artifacts"
    __table_args__ = (
        CheckConstraint("length(sha256) = 64", name="ck_muscle_analysis_artifact_sha256"),
        CheckConstraint("byte_length > 0", name="ck_muscle_analysis_artifact_byte_length"),
        UniqueConstraint(
            "run_id", "artifact_role", "sha256",
            name="uq_muscle_analysis_artifact_run_role_sha256",
        ),
        Index(
            "ix_muscle_analysis_artifacts_run_role_created",
            "run_id", "artifact_role", "created_at",
        ),
    )

    artifact_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("muscle_parameter_analysis_runs.run_id", ondelete="RESTRICT"),
        nullable=False,
    )
    artifact_role: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_length: Mapped[int] = mapped_column(BigInteger, nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by_actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

class MuscleAnalysisWorkerCredentialRecord(Base):
    """独立分析 Worker 凭证登记；数据库仅保存密钥指纹。"""
    __tablename__ = "muscle_analysis_worker_credentials"
    __table_args__ = (
        UniqueConstraint("worker_id", "key_id", name="uq_muscle_analysis_worker_key"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_muscle_analysis_worker_credential_status"),
        CheckConstraint("length(secret_fingerprint) = 64", name="ck_muscle_analysis_worker_fingerprint"),
        Index("ix_muscle_analysis_worker_credentials_status", "status"),
    )

    credential_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes_json: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_by_actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class MuscleAnalysisWorkerTaskLeaseRecord(Base):
    """每个分析运行唯一租约；只保存一次性租约令牌的 SHA-256 摘要。"""
    __tablename__ = "muscle_analysis_worker_task_leases"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_muscle_analysis_worker_lease_run"),
        CheckConstraint("length(lease_token_sha256) = 64", name="ck_muscle_analysis_worker_lease_token_sha256"),
        CheckConstraint("attempt_count >= 1", name="ck_muscle_analysis_worker_lease_attempt"),
        Index("ix_muscle_analysis_worker_leases_expiry", "expires_at"),
        Index("ix_muscle_analysis_worker_leases_resolution", "resolved_at", "expires_at"),
    )

    lease_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("muscle_parameter_analysis_runs.run_id", ondelete="RESTRICT"),
        nullable=False,
    )
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    credential_id: Mapped[str] = mapped_column(
        ForeignKey("muscle_analysis_worker_credentials.credential_id", ondelete="RESTRICT"),
        nullable=False,
    )
    lease_token_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MuscleAnalysisWorkerNonceRecord(Base):
    """分析 Worker 已消费请求 nonce；唯一约束跨进程阻止请求重放。"""
    __tablename__ = "muscle_analysis_worker_nonces"
    __table_args__ = (
        UniqueConstraint("worker_id", "nonce", name="uq_muscle_analysis_worker_nonce_once"),
        CheckConstraint("length(nonce) >= 22", name="ck_muscle_analysis_worker_nonce_length"),
        CheckConstraint("expires_at > created_at", name="ck_muscle_analysis_worker_nonce_expiry"),
        Index("ix_muscle_analysis_worker_nonces_expiry", "expires_at"),
        Index("ix_muscle_analysis_worker_nonces_worker_created", "worker_id", "created_at"),
    )

    nonce_record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    credential_id: Mapped[str] = mapped_column(
        ForeignKey("muscle_analysis_worker_credentials.credential_id", ondelete="RESTRICT"),
        nullable=False,
    )
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


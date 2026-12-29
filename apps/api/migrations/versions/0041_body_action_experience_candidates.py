"""Persist owner-reviewable failure-derived body action experience candidates."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0041_body_action_experience_candidates"
down_revision = "0040_muscle_activation_pose_revision"
branch_labels = None
depends_on = None


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def _candidate_hash(candidate: dict) -> str | None:
    unsigned = {
        key: value for key, value in candidate.items()
        if key not in {"candidate_hash", "candidate_id"}
    }
    try:
        canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def upgrade() -> None:
    op.create_table(
        "body_action_experience_candidates",
        sa.Column("candidate_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("body_action_plans.plan_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_plan_hash", sa.String(length=64), nullable=False),
        sa.Column("failure_checkpoint_hash", sa.String(length=64), nullable=False),
        sa.Column("candidate_sha256", sa.String(length=64), nullable=False),
        sa.Column("failed_step", sa.Integer(), nullable=False),
        sa.Column("candidate", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending_review"),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewed_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected', 'archived')",
            name="ck_body_action_experience_candidate_status",
        ),
        sa.CheckConstraint("failed_step >= 1", name="ck_body_action_experience_candidate_failed_step"),
        sa.UniqueConstraint("entity_id", "candidate_sha256", name="uq_body_action_experience_candidate_hash"),
        sa.UniqueConstraint("plan_id", name="uq_body_action_experience_candidate_plan"),
    )
    op.create_index(
        "ix_body_action_experience_candidates_entity_status",
        "body_action_experience_candidates", ["entity_id", "status"],
    )
    op.create_index(
        "ix_body_action_experience_candidates_created",
        "body_action_experience_candidates", ["entity_id", "created_at"],
    )

    # Backfill candidates already stored in body_action_plans.execution_result.
    # The candidate hash deliberately excludes candidate_id so legacy hashes remain valid.
    bind = op.get_bind()
    rows = list(bind.execute(sa.text(
        "SELECT plan_id, entity_id, simulation_id, plan_sha256, created_by, execution_result, created_at "
        "FROM body_action_plans WHERE execution_result IS NOT NULL"
    )).mappings())
    plan_table = sa.table(
        "body_action_plans",
        sa.column("plan_id", sa.String(length=36)),
        sa.column("execution_result", sa.JSON()),
    )
    candidate_table = sa.table(
        "body_action_experience_candidates",
        sa.column("candidate_id", sa.String(length=36)),
        sa.column("entity_id", sa.String(length=36)),
        sa.column("plan_id", sa.String(length=36)),
        sa.column("simulation_id", sa.String(length=36)),
        sa.column("parent_plan_hash", sa.String(length=64)),
        sa.column("failure_checkpoint_hash", sa.String(length=64)),
        sa.column("candidate_sha256", sa.String(length=64)),
        sa.column("failed_step", sa.Integer()),
        sa.column("candidate", sa.JSON()),
        sa.column("status", sa.String(length=16)),
        sa.column("created_by", sa.String(length=36)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    for row in rows:
        result = _json_value(row["execution_result"])
        if not isinstance(result, dict):
            continue
        candidate = result.get("failure_experience_candidate")
        if not isinstance(candidate, dict):
            continue
        candidate_hash = candidate.get("candidate_hash")
        checkpoint_hash = candidate.get("failure_checkpoint_hash")
        failed_step = candidate.get("failed_step")
        if (
            not isinstance(candidate_hash, str)
            or candidate_hash != _candidate_hash(candidate)
            or not isinstance(checkpoint_hash, str)
            or isinstance(failed_step, bool)
            or not isinstance(failed_step, int)
            or failed_step < 1
            or candidate.get("parent_plan_hash") != row["plan_sha256"]
        ):
            continue
        candidate_id = candidate.get("candidate_id")
        if not isinstance(candidate_id, str) or len(candidate_id) != 36:
            candidate_id = str(uuid4())
            candidate["candidate_id"] = candidate_id
            result["failure_experience_candidate"] = candidate
            bind.execute(
                plan_table.update()
                .where(plan_table.c.plan_id == row["plan_id"])
                .values(execution_result=result)
            )
        created_at = row["created_at"]
        if isinstance(created_at, str):
            try:
                created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            except ValueError:
                created_at = None
        if not isinstance(created_at, datetime):
            created_at = datetime.now(timezone.utc)
        bind.execute(candidate_table.insert().values(
            candidate_id=candidate_id,
            entity_id=row["entity_id"],
            plan_id=row["plan_id"],
            simulation_id=row["simulation_id"],
            parent_plan_hash=row["plan_sha256"],
            failure_checkpoint_hash=checkpoint_hash,
            candidate_sha256=candidate_hash,
            failed_step=failed_step,
            candidate=candidate,
            status="pending_review",
            created_by=row["created_by"],
            created_at=created_at,
        ))


def downgrade() -> None:
    op.drop_index("ix_body_action_experience_candidates_created", table_name="body_action_experience_candidates")
    op.drop_index("ix_body_action_experience_candidates_entity_status", table_name="body_action_experience_candidates")
    op.drop_table("body_action_experience_candidates")

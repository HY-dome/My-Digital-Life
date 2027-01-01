"""分析 Worker 任务租约表。"""
from alembic import op
import sqlalchemy as sa

revision = "0069_muscle_analysis_worker_task_leases"
down_revision = "0068_muscle_analysis_worker_revoker"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_analysis_worker_task_leases",
        sa.Column("lease_id", sa.String(36), primary_key=True),
        sa.Column(
            "run_id", sa.String(36),
            sa.ForeignKey("muscle_parameter_analysis_runs.run_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column(
            "credential_id", sa.String(36),
            sa.ForeignKey("muscle_analysis_worker_credentials.credential_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("lease_token_sha256", sa.String(64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", name="uq_muscle_analysis_worker_lease_run"),
        sa.CheckConstraint("length(lease_token_sha256) = 64", name="ck_muscle_analysis_worker_lease_token_sha256"),
        sa.CheckConstraint("attempt_count >= 1", name="ck_muscle_analysis_worker_lease_attempt"),
    )
    op.create_index(
        "ix_muscle_analysis_worker_leases_expiry",
        "muscle_analysis_worker_task_leases", ["expires_at"],
    )


def downgrade():
    op.drop_index(
        "ix_muscle_analysis_worker_leases_expiry",
        table_name="muscle_analysis_worker_task_leases",
    )
    op.drop_table("muscle_analysis_worker_task_leases")

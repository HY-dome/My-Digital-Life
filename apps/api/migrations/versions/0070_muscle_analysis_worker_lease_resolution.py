"""记录分析 Worker 过期租约的处理时间。

Revision ID: 0070_muscle_analysis_worker_lease_resolution
Revises: 0069_muscle_analysis_worker_task_leases
Create Date: 2027-01-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0070_muscle_analysis_worker_lease_resolution"
down_revision = "0069_muscle_analysis_worker_task_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "muscle_analysis_worker_task_leases",
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_muscle_analysis_worker_leases_resolution",
        "muscle_analysis_worker_task_leases",
        ["resolved_at", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_muscle_analysis_worker_leases_resolution",
        table_name="muscle_analysis_worker_task_leases",
    )
    op.drop_column("muscle_analysis_worker_task_leases", "resolved_at")

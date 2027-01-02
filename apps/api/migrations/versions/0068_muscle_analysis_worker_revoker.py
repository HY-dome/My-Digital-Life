"""记录 Worker 凭证撤销责任主体。"""
from alembic import op
import sqlalchemy as sa

revision = "0068_muscle_analysis_worker_revoker"
down_revision = "0067_muscle_analysis_worker_auth"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column(
        "muscle_analysis_worker_credentials",
        sa.Column("revoked_by_actor_id", sa.String(128), nullable=True),
    )

def downgrade():
    op.drop_column("muscle_analysis_worker_credentials", "revoked_by_actor_id")

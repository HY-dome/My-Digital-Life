"""独立分析 Worker 凭证与请求 nonce 防重放表。"""
from alembic import op
import sqlalchemy as sa

revision = "0067_muscle_analysis_worker_auth"
down_revision = "0066_muscle_analysis_run_artifacts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_analysis_worker_credentials",
        sa.Column("credential_id", sa.String(36), primary_key=True),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("key_id", sa.String(128), nullable=False),
        sa.Column("secret_fingerprint", sa.String(64), nullable=False),
        sa.Column("scopes_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by_actor_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("worker_id", "key_id", name="uq_muscle_analysis_worker_key"),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_muscle_analysis_worker_credential_status"),
        sa.CheckConstraint("length(secret_fingerprint) = 64", name="ck_muscle_analysis_worker_fingerprint"),
    )
    op.create_index(
        "ix_muscle_analysis_worker_credentials_status",
        "muscle_analysis_worker_credentials", ["status"],
    )
    op.create_table(
        "muscle_analysis_worker_nonces",
        sa.Column("nonce_record_id", sa.String(36), primary_key=True),
        sa.Column(
            "credential_id", sa.String(36),
            sa.ForeignKey("muscle_analysis_worker_credentials.credential_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("key_id", sa.String(128), nullable=False),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("worker_id", "nonce", name="uq_muscle_analysis_worker_nonce_once"),
        sa.CheckConstraint("length(nonce) >= 22", name="ck_muscle_analysis_worker_nonce_length"),
        sa.CheckConstraint("expires_at > created_at", name="ck_muscle_analysis_worker_nonce_expiry"),
    )
    op.create_index(
        "ix_muscle_analysis_worker_nonces_expiry",
        "muscle_analysis_worker_nonces", ["expires_at"],
    )
    op.create_index(
        "ix_muscle_analysis_worker_nonces_worker_created",
        "muscle_analysis_worker_nonces", ["worker_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_muscle_analysis_worker_nonces_worker_created", table_name="muscle_analysis_worker_nonces")
    op.drop_index("ix_muscle_analysis_worker_nonces_expiry", table_name="muscle_analysis_worker_nonces")
    op.drop_table("muscle_analysis_worker_nonces")
    op.drop_index("ix_muscle_analysis_worker_credentials_status", table_name="muscle_analysis_worker_credentials")
    op.drop_table("muscle_analysis_worker_credentials")

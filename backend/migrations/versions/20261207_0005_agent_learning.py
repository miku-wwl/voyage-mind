"""Add reviewable TRAIN-only experience and frozen policy records."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261207_0005"
down_revision = "20261207_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "learning_experiences",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experience_type", sa.String(24), nullable=False),
        sa.Column("dataset_version", sa.String(80), nullable=False),
        sa.Column("dataset_sha256", sa.String(64), nullable=False),
        sa.Column("scenario_id", sa.String(120), nullable=False),
        sa.Column("split", sa.String(24), nullable=False, server_default="TRAIN"),
        sa.Column("task_category", sa.String(80), nullable=False),
        sa.Column("strategy", sa.String(80), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reward_value", sa.Numeric(8, 4)),
        sa.Column("failure_category", sa.String(80)),
        sa.Column("tool_sequence_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("provenance_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("review_status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("origin", sa.String(32), nullable=False, server_default="OFFLINE_EVALUATOR"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("dataset_sha256", "scenario_id", "strategy", name="uq_learning_experience_evidence"),
        sa.CheckConstraint("split = 'TRAIN'", name="ck_learning_experience_train_only"),
        sa.CheckConstraint("review_status IN ('PENDING', 'APPROVED', 'REJECTED')", name="ck_learning_experience_review"),
        sa.CheckConstraint("origin = 'OFFLINE_EVALUATOR'", name="ck_learning_experience_origin"),
    )
    op.create_index("ix_learning_experience_category", "learning_experiences", ["dataset_sha256", "task_category", "review_status"])
    op.create_table(
        "learned_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("dataset_version", sa.String(80), nullable=False),
        sa.Column("dataset_sha256", sa.String(64), nullable=False),
        sa.Column("algorithm", sa.String(80), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="FROZEN"),
        sa.Column("training_split", sa.String(24), nullable=False, server_default="TRAIN"),
        sa.Column("training_run_ids_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("source_git_sha", sa.String(64), nullable=False),
        sa.Column("policy_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status = 'FROZEN'", name="ck_learned_policy_frozen"),
        sa.CheckConstraint("training_split = 'TRAIN'", name="ck_learned_policy_train_only"),
    )


def downgrade() -> None:
    raise RuntimeError("Refusing to drop learned policies or reviewed research experiences automatically.")

"""Repair additive budget and learning schema drift in older research databases."""

import sqlalchemy as sa
from alembic import op

revision = "20261208_0007"
down_revision = "20261207_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "model_call_attempts" in tables:
        columns = {item["name"] for item in inspector.get_columns("model_call_attempts")}
        if "response_evidence_sha256" not in columns:
            op.add_column(
                "model_call_attempts",
                sa.Column("response_evidence_sha256", sa.String(length=64), nullable=True),
            )

    if "model_usage_ledger_events" in tables:
        indexes = {item["name"] for item in inspector.get_indexes("model_usage_ledger_events")}
        if "uq_model_usage_ledger_provider_request_id" not in indexes:
            op.create_index(
                "uq_model_usage_ledger_provider_request_id",
                "model_usage_ledger_events",
                ["campaign_id", "provider", "provider_request_id"],
                unique=True,
                postgresql_where=sa.text(
                    "provider_request_id IS NOT NULL AND event_type IN ('SETTLED', 'USAGE_UNKNOWN')"
                ),
            )

    if "learning_experiences" in tables:
        indexes = {item["name"] for item in inspector.get_indexes("learning_experiences")}
        if "ix_learning_experience_category" not in indexes:
            op.create_index(
                "ix_learning_experience_category",
                "learning_experiences",
                ["dataset_sha256", "task_category", "review_status"],
            )


def downgrade() -> None:
    raise RuntimeError("Refusing to remove persisted response evidence or research indexes.")

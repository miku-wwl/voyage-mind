"""Persist conservative model-call budget reservations and usage."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261206_0002"
down_revision = "20261206_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("model_budget_cap_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
    )
    op.add_column(
        "agent_runs",
        sa.Column("reserved_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
    )
    op.add_column(
        "agent_runs",
        sa.Column("unknown_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
    )
    op.add_column(
        "agent_runs",
        sa.Column(
            "budget_batch_id",
            sa.String(120),
            nullable=False,
            server_default="voyagemind-default",
        ),
    )
    op.create_table(
        "model_budget_batches",
        sa.Column("batch_id", sa.String(120), primary_key=True),
        sa.Column("cap_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("reserved_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("unknown_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "model_call_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "batch_id",
            sa.String(120),
            sa.ForeignKey("model_budget_batches.batch_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("call_kind", sa.String(80), nullable=False),
        sa.Column("provider", sa.String(80), nullable=False),
        sa.Column("model_name", sa.String(160), nullable=False),
        sa.Column("pricing_version", sa.String(120), nullable=False),
        sa.Column("input_token_estimate", sa.Integer(), nullable=False),
        sa.Column("output_token_limit", sa.Integer(), nullable=False),
        sa.Column("input_price_usd_per_million", sa.Numeric(12, 6), nullable=False),
        sa.Column("output_price_usd_per_million", sa.Numeric(12, 6), nullable=False),
        sa.Column("reserved_cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6)),
        sa.Column("status", sa.String(24), nullable=False, server_default="RESERVED"),
        sa.Column("failure_type", sa.String(120)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_model_call_attempts_run_created",
        "model_call_attempts",
        ["run_id", "created_at"],
    )
    op.create_index("ix_model_call_attempts_status", "model_call_attempts", ["status"])


def downgrade() -> None:
    raise RuntimeError(
        "The model budget ledger is an audit record; refusing to drop usage history in an automatic downgrade."
    )

"""Add layered memory records without changing existing preference data."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261206_0003"
down_revision = "20261206_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("memory_type", sa.String(24), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False, server_default="1.000"),
        sa.Column("provenance", sa.String(32), nullable=False),
        sa.Column("user_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source_ref", sa.String(200)),
        sa.Column("tags_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "memory_type IN ('EPISODIC', 'SEMANTIC', 'PROCEDURAL')",
            name="ck_memory_records_type",
        ),
        sa.CheckConstraint(
            "provenance IN ('USER_EXPLICIT', 'USER_CONFIRMED', 'AGENT_INFERRED', 'SYSTEM_OBSERVED', 'USER_FEEDBACK', 'IMPORT')",
            name="ck_memory_records_provenance",
        ),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_records_confidence"),
    )
    op.create_index("ix_memory_records_type_enabled", "memory_records", ["memory_type", "enabled"])
    op.create_index("ix_memory_records_key", "memory_records", ["key"])


def downgrade() -> None:
    raise RuntimeError("Refusing to drop user-controlled memory records during an automatic downgrade.")

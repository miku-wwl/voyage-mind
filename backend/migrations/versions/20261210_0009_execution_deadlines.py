"""Record execution deadlines and timeout causes without changing run status enums."""

import sqlalchemy as sa
from alembic import op

revision = "20261210_0009"
down_revision = "20261210_0008"
branch_labels = None
depends_on = None

TABLES = ("agent_runs", "evaluation_runs")
TIMESTAMPS = ("execution_queued_at", "execution_claimed_at", "execution_deadline_at")


def upgrade() -> None:
    for table in TABLES:
        for name in TIMESTAMPS:
            op.add_column(table, sa.Column(name, sa.DateTime(timezone=True)))
        op.add_column(table, sa.Column("execution_failure_kind", sa.String(40)))
    op.create_table(
        "travel_provider_limits",
        sa.Column("provider", sa.String(40), primary_key=True),
        sa.Column("utc_day", sa.Date(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("last_dispatch_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    for table in TABLES:
        active = op.get_bind().scalar(sa.text(
            f"SELECT count(*) FROM {table} WHERE execution_managed AND status IN ('queued', 'running')"
        ))
        if active:
            raise RuntimeError("Drain product work before removing execution deadlines.")
        op.drop_column(table, "execution_failure_kind")
        for name in reversed(TIMESTAMPS):
            op.drop_column(table, name)
    op.drop_table("travel_provider_limits")

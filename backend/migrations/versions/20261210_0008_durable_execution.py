"""Add product execution leases and adopt identifiable v2.0.1 runs."""

import sqlalchemy as sa
from alembic import op

revision = "20261210_0008"
down_revision = "20261208_0007"
branch_labels = None
depends_on = None

TABLES = ("agent_runs", "evaluation_runs")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("execution_managed", sa.Boolean(), nullable=False, server_default=sa.false()))
        op.add_column(table, sa.Column("execution_attempt", sa.Integer(), nullable=False, server_default="0"))
        op.add_column(table, sa.Column("execution_started", sa.Boolean(), nullable=False, server_default=sa.false()))
        op.add_column(table, sa.Column("lease_expires_at", sa.DateTime(timezone=True)))
        op.add_column(table, sa.Column("recovery_status", sa.String(32)))
        op.create_index(
            f"ix_{table}_managed_work", table, ["status", "lease_expires_at"],
            postgresql_where=sa.text("execution_managed AND status IN ('queued', 'running')"),
        )
    op.add_column("agent_runs", sa.Column("resume_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("evaluation_runs", sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()))

    # The old API stamped these events before dispatch. Script-originated runs
    # and ledger anchors have other markers and stay outside product ownership.
    op.execute("""
        WITH legacy_api_runs AS (
            SELECT r.id, (
                r.status = 'queued' AND r.started_at IS NULL
                AND r.model_provider = 'FIXTURE_MODEL'
                AND NOT EXISTS (SELECT 1 FROM model_call_attempts a WHERE a.run_id = r.id)
            ) AS safe_to_queue
            FROM agent_runs r
            WHERE r.status IN ('queued', 'running') AND EXISTS (
                SELECT 1 FROM agent_events e WHERE e.run_id = r.id AND e.node = 'api'
                AND e.event_type IN ('run.queued', 'run.resuming')
            )
        )
        UPDATE agent_runs r
        SET execution_managed = true, execution_started = NOT old.safe_to_queue,
            status = CASE WHEN old.safe_to_queue THEN 'queued' ELSE 'running' END,
            lease_expires_at = CASE WHEN old.safe_to_queue THEN NULL ELSE clock_timestamp() END
        FROM legacy_api_runs old WHERE old.id = r.id
    """)
    # v2.0.1 exposed running before an evaluator actually acquired work. These
    # identifiable API rows have uncertain progress, so reconcile them once.
    op.execute("""
        UPDATE evaluation_runs
        SET execution_managed = true, execution_started = true,
            lease_expires_at = clock_timestamp()
        WHERE status = 'running' AND manifest_json ->> 'status' = 'QUEUED'
        AND manifest_json ->> 'budget_scope' =
            'offline fixture/deterministic run; no live model or travel provider'
    """)


def downgrade() -> None:
    for table in TABLES:
        live = op.get_bind().scalar(sa.text(
            f"SELECT count(*) FROM {table} WHERE execution_managed AND status IN ('queued', 'running')"
        ))
        if live:
            raise RuntimeError("Drain or cancel managed product work before downgrading the execution schema.")
    op.drop_column("evaluation_runs", "cancel_requested")
    op.drop_column("agent_runs", "resume_pending")
    for table in TABLES:
        op.drop_index(f"ix_{table}_managed_work", table_name=table)
        for column in ("recovery_status", "lease_expires_at", "execution_started", "execution_attempt", "execution_managed"):
            op.drop_column(table, column)

"""Record execution deadlines and preserve verified late provider settlement."""

import sqlalchemy as sa
from alembic import op

revision = "20261210_0009"
down_revision = "20261210_0008"
branch_labels = None
depends_on = None

TABLES = ("agent_runs", "evaluation_runs")
TIMESTAMPS = ("execution_queued_at", "execution_claimed_at", "execution_deadline_at")
LEDGER = "model_usage_ledger_events"
LEGACY_DELTA = "ck_model_usage_unknown_delta_nonnegative"
VERIFIED_DELTA = "ck_model_usage_verified_late_delta"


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
    op.drop_constraint(LEGACY_DELTA, LEDGER, type_="check")
    op.create_check_constraint(VERIFIED_DELTA, LEDGER, """
        (unknown_delta_usd >= 0 AND event_type <> 'VERIFIED_LATE_SETTLEMENT')
        OR (unknown_delta_usd < 0 AND event_type = 'VERIFIED_LATE_SETTLEMENT'
            AND reserved_delta_usd = 0 AND attempt_id IS NOT NULL
            AND evidence_sha256 IS NOT NULL
            AND (NULLIF(provider_request_id, '') IS NOT NULL OR NULLIF(provider_response_id, '') IS NOT NULL)
            AND input_tokens IS NOT NULL AND input_tokens >= 0
            AND output_tokens IS NOT NULL AND output_tokens >= 0)
    """)
    op.execute("""
        CREATE FUNCTION guard_verified_late_usage() RETURNS trigger AS $$
        BEGIN
            IF NEW.event_type = 'VERIFIED_LATE_SETTLEMENT' AND NOT EXISTS (
                SELECT 1 FROM model_call_attempts a
                JOIN model_usage_ledger_events held ON held.attempt_id = a.id
                  AND held.campaign_id = NEW.campaign_id AND held.provider = NEW.provider
                  AND held.event_type = 'USAGE_UNKNOWN'
                WHERE a.id = NEW.attempt_id AND a.campaign_id = NEW.campaign_id
                  AND a.provider = NEW.provider AND a.batch_id = NEW.batch_id
                  AND a.response_evidence_sha256 = NEW.evidence_sha256
                  AND a.response_evidence_json->>'attempt_id' = NEW.attempt_id::text
                  AND a.response_evidence_json->>'input_tokens' = NEW.input_tokens::text
                  AND a.response_evidence_json->>'output_tokens' = NEW.output_tokens::text
                  AND (
                    (a.provider_request_id = NEW.provider_request_id
                     AND a.response_evidence_json->>'provider_request_id' = NEW.provider_request_id)
                    OR (a.provider_response_id = NEW.provider_response_id
                        AND a.response_evidence_json->>'provider_response_id' = NEW.provider_response_id)
                  )
                  AND held.unknown_delta_usd = -NEW.unknown_delta_usd
                  AND NOT EXISTS (
                      SELECT 1 FROM model_usage_ledger_events settled
                      WHERE settled.attempt_id = a.id AND settled.event_type = 'VERIFIED_LATE_SETTLEMENT'
                  )
            ) THEN
                RAISE EXCEPTION 'Verified late settlement requires a matching model attempt and held usage'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF EXISTS (
                SELECT 1 FROM model_usage_ledger_events correlated
                WHERE correlated.campaign_id = NEW.campaign_id AND correlated.provider = NEW.provider
                  AND correlated.attempt_id IS DISTINCT FROM NEW.attempt_id
                  AND (correlated.event_type = 'VERIFIED_LATE_SETTLEMENT'
                       OR NEW.event_type = 'VERIFIED_LATE_SETTLEMENT')
                  AND (
                    correlated.provider_request_id = NULLIF(NEW.provider_request_id, '')
                    OR correlated.provider_response_id = NULLIF(NEW.provider_response_id, '')
                  )
            ) THEN
                RAISE EXCEPTION 'Provider usage is already associated with another attempt'
                    USING ERRCODE = 'unique_violation';
            END IF;
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER guard_verified_late_usage_insert
        BEFORE INSERT ON model_usage_ledger_events FOR EACH ROW
        WHEN (NEW.event_type IN ('SETTLED', 'USAGE_UNKNOWN', 'VERIFIED_LATE_SETTLEMENT'))
        EXECUTE FUNCTION guard_verified_late_usage()
    """)


def downgrade() -> None:
    has_late_usage = op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM model_usage_ledger_events WHERE event_type = 'VERIFIED_LATE_SETTLEMENT')"
    ))
    if has_late_usage:
        raise RuntimeError("Preserve appended usage evidence and roll back using the verified pre-upgrade backup.")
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
    op.execute("DROP TRIGGER guard_verified_late_usage_insert ON model_usage_ledger_events")
    op.execute("DROP FUNCTION guard_verified_late_usage()")
    op.drop_constraint(VERIFIED_DELTA, LEDGER, type_="check")
    op.create_check_constraint(LEGACY_DELTA, LEDGER, "unknown_delta_usd >= 0")

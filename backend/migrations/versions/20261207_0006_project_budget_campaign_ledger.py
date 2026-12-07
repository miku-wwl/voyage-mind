"""Add a project-wide, provider-scoped budget pool and append-only usage ledger."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261207_0006"
down_revision = "20261207_0005"
branch_labels = None
depends_on = None

CAMPAIGN_ID = "voyagemind-research-2026-12-07"
AUTHORIZED_SOURCE_MANIFEST_SHA256 = "68230dbcda47dd737fadfce077637511d008c9315ec8bb5cde42adf2d22246d6"


def upgrade() -> None:
    op.add_column("model_budget_batches", sa.Column("campaign_id", sa.String(120), nullable=True))
    op.add_column("model_call_attempts", sa.Column("campaign_id", sa.String(120), nullable=True))
    op.add_column("model_call_attempts", sa.Column("experiment_id", sa.String(160), nullable=True))
    op.add_column("model_call_attempts", sa.Column("operation_key", sa.String(64), nullable=True))
    op.add_column(
        "model_call_attempts", sa.Column("provider_request_id", sa.String(200), nullable=True)
    )
    op.add_column(
        "model_call_attempts", sa.Column("provider_response_id", sa.String(200), nullable=True)
    )
    op.add_column(
        "model_call_attempts",
        sa.Column("response_evidence_json", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "model_call_attempts", sa.Column("response_evidence_sha256", sa.String(64), nullable=True)
    )
    op.create_unique_constraint(
        "uq_model_call_attempt_run_operation",
        "model_call_attempts",
        ["run_id", "operation_key"],
    )

    op.create_table(
        "model_budget_campaigns",
        sa.Column("campaign_id", sa.String(120), primary_key=True),
        sa.Column("provider", sa.String(80), primary_key=True),
        sa.Column("cap_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("reserved_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("unknown_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reconciliation_status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("source_manifest_sha256", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("cap_usd >= 0", name="ck_model_budget_campaign_cap_nonnegative"),
        sa.CheckConstraint(
            "reserved_cost_usd >= 0", name="ck_model_budget_campaign_reserved_nonnegative"
        ),
        sa.CheckConstraint(
            "estimated_cost_usd >= 0", name="ck_model_budget_campaign_estimated_nonnegative"
        ),
        sa.CheckConstraint(
            "unknown_cost_usd >= 0", name="ck_model_budget_campaign_unknown_nonnegative"
        ),
        sa.CheckConstraint(
            "reconciliation_status IN ('PENDING', 'READY', 'OVERSPENT')",
            name="ck_model_budget_campaign_reconciliation",
        ),
    )
    op.create_table(
        "model_usage_ledger_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("idempotency_key", sa.String(240), nullable=False, unique=True),
        sa.Column("campaign_id", sa.String(120), nullable=False),
        sa.Column("provider", sa.String(80), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("attempt_id", postgresql.UUID(as_uuid=True)),
        sa.Column("experiment_id", sa.String(160)),
        sa.Column("batch_id", sa.String(120)),
        sa.Column("call_kind", sa.String(80)),
        sa.Column("model_name", sa.String(160)),
        sa.Column("pricing_version", sa.String(120)),
        sa.Column("provider_request_id", sa.String(200)),
        sa.Column("provider_response_id", sa.String(200)),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("reserved_delta_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("estimated_delta_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("unknown_delta_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("evidence_ref", sa.String(500)),
        sa.Column("evidence_sha256", sa.String(64)),
        sa.Column("previous_event_sha256", sa.String(64)),
        sa.Column("event_sha256", sa.String(64), nullable=False),
        sa.Column("details_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["campaign_id", "provider"],
            ["model_budget_campaigns.campaign_id", "model_budget_campaigns.provider"],
            ondelete="RESTRICT",
            name="fk_model_usage_ledger_campaign_provider",
        ),
        sa.UniqueConstraint(
            "campaign_id", "provider", "event_sequence", name="uq_model_usage_ledger_sequence"
        ),
        sa.CheckConstraint(
            "reserved_delta_usd >= -999999.999999", name="ck_model_usage_reserved_delta_range"
        ),
        sa.CheckConstraint(
            "estimated_delta_usd >= 0", name="ck_model_usage_estimated_delta_nonnegative"
        ),
        sa.CheckConstraint(
            "unknown_delta_usd >= 0", name="ck_model_usage_unknown_delta_nonnegative"
        ),
    )
    op.create_index(
        "ix_model_usage_ledger_campaign_created",
        "model_usage_ledger_events",
        ["campaign_id", "provider", "created_at"],
    )
    op.create_index(
        "uq_model_usage_ledger_provider_request_id",
        "model_usage_ledger_events",
        ["campaign_id", "provider", "provider_request_id"],
        unique=True,
        postgresql_where=sa.text(
            "provider_request_id IS NOT NULL AND event_type IN ('SETTLED', 'USAGE_UNKNOWN')"
        ),
    )

    op.execute(
        f"INSERT INTO model_budget_campaigns "
        f"(campaign_id, provider, cap_usd, reconciliation_status, created_at, updated_at) "
        f"VALUES ('{CAMPAIGN_ID}', 'DEEPSEEK_API', 1.000000, 'PENDING', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
        f"('{CAMPAIGN_ID}', 'AWS_BEDROCK', 4.000000, 'PENDING', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )

    op.execute(
        """
        CREATE FUNCTION reject_model_usage_ledger_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'model_usage_ledger_events is append-only';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_usage_ledger_append_only
        BEFORE UPDATE OR DELETE ON model_usage_ledger_events
        FOR EACH ROW EXECUTE FUNCTION reject_model_usage_ledger_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_usage_ledger_no_truncate
        BEFORE TRUNCATE ON model_usage_ledger_events
        FOR EACH STATEMENT EXECUTE FUNCTION reject_model_usage_ledger_mutation();
        """
    )
    op.execute(
        """
        CREATE FUNCTION protect_model_call_attempt_response_evidence() RETURNS trigger AS $$
        BEGIN
            IF (OLD.response_evidence_json IS NOT NULL OR OLD.response_evidence_sha256 IS NOT NULL)
               AND ROW(NEW.response_evidence_json, NEW.response_evidence_sha256)
                   IS DISTINCT FROM ROW(OLD.response_evidence_json, OLD.response_evidence_sha256) THEN
                RAISE EXCEPTION 'model call response evidence is immutable after first persistence';
            END IF;
            IF (NEW.response_evidence_json IS NULL) <> (NEW.response_evidence_sha256 IS NULL) THEN
                RAISE EXCEPTION 'model call response evidence and digest must be written together';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_call_attempt_response_evidence_immutable
        BEFORE UPDATE ON model_call_attempts
        FOR EACH ROW EXECUTE FUNCTION protect_model_call_attempt_response_evidence();
        """
    )
    op.execute(
        f"""
        CREATE FUNCTION protect_model_budget_campaign_identity() RETURNS trigger AS $$
        BEGIN
            IF NEW.campaign_id IS DISTINCT FROM OLD.campaign_id
               OR NEW.provider IS DISTINCT FROM OLD.provider
               OR NEW.cap_usd IS DISTINCT FROM OLD.cap_usd THEN
                RAISE EXCEPTION 'model budget campaign identity and cap are immutable';
            END IF;
            IF NEW.campaign_id = '{CAMPAIGN_ID}'
               AND NEW.provider IN ('DEEPSEEK_API', 'AWS_BEDROCK') THEN
                IF NEW.source_manifest_sha256 IS NOT NULL
                   AND NEW.source_manifest_sha256 <> '{AUTHORIZED_SOURCE_MANIFEST_SHA256}' THEN
                    RAISE EXCEPTION 'model budget campaign source manifest is not authorized';
                END IF;
                IF OLD.source_manifest_sha256 IS NOT NULL
                   AND NEW.source_manifest_sha256 IS DISTINCT FROM OLD.source_manifest_sha256 THEN
                    RAISE EXCEPTION 'model budget campaign source manifest is immutable';
                END IF;
                IF NEW.reconciliation_status = 'READY'
                   AND NEW.source_manifest_sha256 IS DISTINCT FROM '{AUTHORIZED_SOURCE_MANIFEST_SHA256}' THEN
                    RAISE EXCEPTION 'ready model budget campaign requires the authorized import manifest';
                END IF;
            END IF;
            IF OLD.reconciliation_status = 'PENDING'
               AND NEW.reconciliation_status NOT IN ('PENDING', 'READY') THEN
                RAISE EXCEPTION 'pending model budget campaign cannot skip reconciliation';
            END IF;
            IF OLD.reconciliation_status = 'READY'
               AND NEW.reconciliation_status NOT IN ('READY', 'OVERSPENT') THEN
                RAISE EXCEPTION 'ready model budget campaign cannot be reset';
            END IF;
            IF OLD.reconciliation_status = 'OVERSPENT'
               AND NEW.reconciliation_status <> 'OVERSPENT' THEN
                RAISE EXCEPTION 'overspent model budget campaign cannot be reopened';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_budget_campaign_immutable_identity
        BEFORE UPDATE ON model_budget_campaigns
        FOR EACH ROW EXECUTE FUNCTION protect_model_budget_campaign_identity();
        """
    )
    op.execute(
        """
        CREATE FUNCTION validate_model_budget_campaign_ledger_totals() RETURNS trigger AS $$
        DECLARE
            ledger_reserved numeric(12, 6);
            ledger_estimated numeric(12, 6);
            ledger_unknown numeric(12, 6);
            ledger_input_tokens bigint;
            ledger_output_tokens bigint;
        BEGIN
            IF ROW(NEW.reserved_cost_usd, NEW.estimated_cost_usd, NEW.unknown_cost_usd,
                   NEW.input_tokens, NEW.output_tokens)
               IS DISTINCT FROM
               ROW(OLD.reserved_cost_usd, OLD.estimated_cost_usd, OLD.unknown_cost_usd,
                   OLD.input_tokens, OLD.output_tokens) THEN
                SELECT COALESCE(SUM(reserved_delta_usd), 0),
                       COALESCE(SUM(estimated_delta_usd), 0),
                       COALESCE(SUM(unknown_delta_usd), 0),
                       COALESCE(SUM(input_tokens), 0),
                       COALESCE(SUM(output_tokens), 0)
                  INTO ledger_reserved, ledger_estimated, ledger_unknown,
                       ledger_input_tokens, ledger_output_tokens
                  FROM model_usage_ledger_events
                 WHERE campaign_id = NEW.campaign_id AND provider = NEW.provider;
                IF ROW(NEW.reserved_cost_usd, NEW.estimated_cost_usd, NEW.unknown_cost_usd,
                       NEW.input_tokens::bigint, NEW.output_tokens::bigint)
                   IS DISTINCT FROM
                   ROW(ledger_reserved, ledger_estimated, ledger_unknown,
                       ledger_input_tokens, ledger_output_tokens) THEN
                    RAISE EXCEPTION 'model budget campaign totals must equal append-only ledger totals';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_budget_campaign_totals_from_ledger
        BEFORE UPDATE ON model_budget_campaigns
        FOR EACH ROW EXECUTE FUNCTION validate_model_budget_campaign_ledger_totals();
        """
    )
    op.execute(
        """
        CREATE FUNCTION verify_model_budget_campaign_totals_after_event() RETURNS trigger AS $$
        DECLARE
            campaign_reserved numeric(12, 6);
            campaign_estimated numeric(12, 6);
            campaign_unknown numeric(12, 6);
            campaign_input_tokens integer;
            campaign_output_tokens integer;
            ledger_reserved numeric(12, 6);
            ledger_estimated numeric(12, 6);
            ledger_unknown numeric(12, 6);
            ledger_input_tokens bigint;
            ledger_output_tokens bigint;
        BEGIN
            SELECT reserved_cost_usd, estimated_cost_usd, unknown_cost_usd, input_tokens, output_tokens
              INTO campaign_reserved, campaign_estimated, campaign_unknown,
                   campaign_input_tokens, campaign_output_tokens
              FROM model_budget_campaigns
             WHERE campaign_id = NEW.campaign_id AND provider = NEW.provider;
            SELECT COALESCE(SUM(reserved_delta_usd), 0),
                   COALESCE(SUM(estimated_delta_usd), 0),
                   COALESCE(SUM(unknown_delta_usd), 0),
                   COALESCE(SUM(input_tokens), 0),
                   COALESCE(SUM(output_tokens), 0)
              INTO ledger_reserved, ledger_estimated, ledger_unknown,
                   ledger_input_tokens, ledger_output_tokens
              FROM model_usage_ledger_events
             WHERE campaign_id = NEW.campaign_id AND provider = NEW.provider;
            IF ROW(campaign_reserved, campaign_estimated, campaign_unknown,
                   campaign_input_tokens::bigint, campaign_output_tokens::bigint)
               IS DISTINCT FROM
               ROW(ledger_reserved, ledger_estimated, ledger_unknown,
                   ledger_input_tokens, ledger_output_tokens) THEN
                RAISE EXCEPTION 'model budget campaign totals must reconcile with ledger at commit';
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_model_usage_ledger_totals_deferred
        AFTER INSERT ON model_usage_ledger_events
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION verify_model_budget_campaign_totals_after_event();
        """
    )
    op.execute(
        """
        CREATE FUNCTION reject_model_budget_campaign_delete() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'model budget campaign history cannot be deleted or truncated';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_budget_campaign_no_delete
        BEFORE DELETE ON model_budget_campaigns
        FOR EACH ROW EXECUTE FUNCTION reject_model_budget_campaign_delete();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_model_budget_campaign_no_truncate
        BEFORE TRUNCATE ON model_budget_campaigns
        FOR EACH STATEMENT EXECUTE FUNCTION reject_model_budget_campaign_delete();
        """
    )


def downgrade() -> None:
    raise RuntimeError("Refusing to remove cumulative budget history or its append-only ledger.")

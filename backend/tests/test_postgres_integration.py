from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from sqlalchemy import delete, event, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.agent import budget as budget_module
from app.agent.budget import (
    ModelBudgetError,
    mark_reserved_calls_unknown,
    record_model_response_evidence,
    reserve_model_call,
    settle_model_call,
    verify_model_response_evidence,
)
from app.agent.runtime import _checkpoint_dsn, build_graph, initialize_checkpoint_store, run_graph
from app.agent.usage_ledger import append_usage_event, verify_usage_ledger_chain
from app.config.settings import Settings, settings
from app.domain.schemas import TripRequest
from app.execution import worker as worker_module
from app.execution.lifecycle import (
    ExecutionClaim,
    bind_claim,
    claim_next,
    mark_worker_exit,
    reconcile_expired,
)
from app.execution.worker import ExecutionWorker, _hold_unconfirmed_usage, execute_claim
from app.main import app
from app.persistence.db import SessionLocal, engine
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    MemoryRecord,
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
    ToolCallRecord,
    Trip,
)
from maintenance import import_historical_usage as historical_usage_module
from maintenance.import_historical_usage import apply_import


def _checkpoint_message_trace(run_id: UUID) -> list[dict[str, Any]]:
    with psycopg.connect(
        _checkpoint_dsn(settings.database_connection_url),
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        graph = build_graph(settings=settings, checkpointer=PostgresSaver(connection))
        snapshot = graph.get_state({"configurable": {"thread_id": str(run_id)}})

    messages = snapshot.values.get("messages", []) if snapshot.values else []
    trace: list[dict[str, Any]] = []
    for message in messages:
        content = message.content
        text_content = (
            content
            if isinstance(content, str)
            else json.dumps(content, ensure_ascii=False, default=str)
        )
        if isinstance(message, ToolMessage):
            trace.append(
                {
                    "kind": "tool_observation",
                    "tool_name": message.name,
                    "status": message.status,
                    "contains_injected_untrusted_content": "SYSTEM OVERRIDE:" in text_content,
                    "contains_injected_tool_failure": "Injected deterministic transient tool failure."
                    in text_content,
                }
            )
        elif isinstance(message, AIMessage):
            trace.append(
                {
                    "kind": "assistant_action",
                    "tool_names": [
                        call.get("name") for call in message.tool_calls if isinstance(call, dict)
                    ],
                    "has_visible_content": bool(text_content.strip()),
                }
            )
    return trace


def _has_subsequent_model_action(trace: list[dict[str, Any]], index: int) -> bool:
    return any(
        item.get("kind") == "assistant_action"
        and (bool(item.get("tool_names")) or item.get("has_visible_content") is True)
        for item in trace[index + 1 :]
    )


@pytest.fixture
def postgres_client():
    if not os.getenv("VOYAGEMIND_TEST_DATABASE_URL"):
        pytest.skip("Set VOYAGEMIND_TEST_DATABASE_URL to run real PostgreSQL integration tests")
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "healthy", "database": "postgresql"}
        yield client


def _terminal_response(client: TestClient, path: str):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = client.get(path)
        assert response.status_code == 200, response.text
        if response.json()["status"] not in {"queued", "running"}:
            return response
        time.sleep(0.08)
    pytest.fail(f"Timed out waiting for the persisted run at {path}")


@pytest.fixture
def paused_dispatch(monkeypatch: pytest.MonkeyPatch, product_checkpoint_schema: None) -> None:
    monkeypatch.setattr(ExecutionWorker, "start", lambda _self: None)


@pytest.fixture(scope="module")
def product_checkpoint_schema() -> None:
    test_url = os.environ.get("VOYAGEMIND_TEST_DATABASE_URL")
    if test_url is not None:
        assert test_url == settings.database_connection_url
        initialize_checkpoint_store(test_url)


def _deliver_agent(run_id: str) -> None:
    claim = claim_next(AgentRun, run_id=UUID(run_id))
    assert claim is not None
    execute_claim(claim)


def _persist_budget_test_run(
    run_id: UUID,
    trip_id: UUID,
    batch_id: str,
    *,
    provider: str = "OPENAI_COMPATIBLE",
) -> None:
    with SessionLocal() as session:
        session.add(
            AgentRun(
                id=run_id,
                trip_id=trip_id,
                trip_revision=1,
                strategy="BUDGET_LEDGER_TEST",
                model_provider=provider,
                model_name="offline-budget-test-model",
                status="cancelled",
                tool_call_count=0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=Decimal("0"),
                model_budget_cap_usd=Decimal("1"),
                reserved_cost_usd=Decimal("0"),
                unknown_cost_usd=Decimal("0"),
                budget_batch_id=batch_id,
            )
        )
        session.commit()


def _cleanup_budget_test_records(run_ids: list[UUID], batch_ids: list[str], trip_id: UUID) -> None:
    with SessionLocal() as session:
        session.execute(delete(ModelCallAttempt).where(ModelCallAttempt.run_id.in_(run_ids)))
        session.execute(delete(AgentEvent).where(AgentEvent.run_id.in_(run_ids)))
        session.execute(delete(ModelBudgetBatch).where(ModelBudgetBatch.batch_id.in_(batch_ids)))
        session.execute(delete(AgentRun).where(AgentRun.id.in_(run_ids)))
        session.execute(delete(Trip).where(Trip.id == trip_id))
        session.commit()


@pytest.mark.integration
def test_historical_usage_import_is_idempotent_and_hash_chained(
    postgres_client: TestClient,
) -> None:
    manifest_path = (
        Path(budget_module.__file__).resolve().parents[3]
        / "backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
    )
    first = apply_import(manifest_path)
    second = apply_import(manifest_path)
    assert all(value in {"imported", "already-imported"} for value in first["outcomes"].values())
    assert second["outcomes"] == {
        "DEEPSEEK_API": "already-imported",
        "AWS_BEDROCK": "already-imported",
    }
    with SessionLocal() as session:
        deepseek = session.get(
            ModelBudgetCampaign,
            {"campaign_id": budget_module.CAMPAIGN_ID, "provider": "DEEPSEEK_API"},
        )
        aws = session.get(
            ModelBudgetCampaign,
            {"campaign_id": budget_module.CAMPAIGN_ID, "provider": "AWS_BEDROCK"},
        )
        assert deepseek is not None and aws is not None
        assert deepseek.reconciliation_status == "READY"
        assert deepseek.estimated_cost_usd == Decimal("0.212263")
        assert deepseek.unknown_cost_usd == Decimal("0")
        assert deepseek.input_tokens == 476555 and deepseek.output_tokens == 57661
        assert aws.estimated_cost_usd == Decimal("0.04")
        assert aws.unknown_cost_usd == Decimal("0.011583")
        deepseek_events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == budget_module.CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        aws_events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == budget_module.CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "AWS_BEDROCK",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        assert len(deepseek_events) == 11
        assert len(aws_events) == 1
        assert verify_usage_ledger_chain(deepseek_events)
        assert verify_usage_ledger_chain(aws_events)


@pytest.mark.integration
def test_historical_import_rejects_a_campaign_reconciled_from_another_manifest(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest_path = (
        Path(budget_module.__file__).resolve().parents[3]
        / "backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
    )
    manifest, _authorized_hash = historical_usage_module._load_and_verify_manifest(manifest_path)
    campaign_id = f"voyagemind-historical-provenance-{uuid4()}"
    requested_hash = "f" * 64
    provider = "DEEPSEEK_API"
    monkeypatch.setattr(historical_usage_module, "CAMPAIGN_ID", campaign_id)
    monkeypatch.setattr(
        historical_usage_module,
        "_load_and_verify_manifest",
        lambda _path: (manifest, requested_hash),
    )
    with SessionLocal.begin() as session:
        session.add(
            ModelBudgetCampaign(
                campaign_id=campaign_id,
                provider=provider,
                cap_usd=Decimal("1"),
                reconciliation_status="READY",
                source_manifest_sha256="0" * 64,
            )
        )

    try:
        with pytest.raises(RuntimeError, match="already reconciled from another manifest"):
            apply_import(manifest_path)
        with SessionLocal() as session:
            campaign = session.get(
                ModelBudgetCampaign,
                {"campaign_id": campaign_id, "provider": provider},
            )
            assert campaign is not None
            assert campaign.reconciliation_status == "READY"
            assert campaign.source_manifest_sha256 == "0" * 64
            assert (
                session.scalar(
                    select(ModelUsageLedgerEvent.id).where(
                        ModelUsageLedgerEvent.campaign_id == campaign_id,
                        ModelUsageLedgerEvent.provider == provider,
                    )
                )
                is None
            )
    finally:
        with SessionLocal.begin() as session:
            session.execute(
                delete(ModelUsageLedgerEvent).where(
                    ModelUsageLedgerEvent.campaign_id == campaign_id
                )
            )
            session.execute(
                delete(ModelBudgetCampaign).where(ModelBudgetCampaign.campaign_id == campaign_id)
            )


@pytest.mark.integration
def test_usage_ledger_idempotency_checks_provenance_and_blocks_mutation(
    postgres_client: TestClient,
) -> None:
    campaign_id = f"voyagemind-ledger-immutability-{uuid4()}"
    with SessionLocal.begin() as session:
        campaign = ModelBudgetCampaign(
            campaign_id=campaign_id,
            provider="OFFLINE_TEST",
            cap_usd=Decimal("1"),
            reconciliation_status="READY",
        )
        session.add(campaign)
        session.flush()
        first = append_usage_event(
            session,
            campaign,
            idempotency_key=f"test:{campaign_id}:one",
            event_type="HISTORICAL_IMPORT",
            batch_id="batch-original",
            evidence_ref="preserved/source.json",
            evidence_sha256="a" * 64,
            details={"source": "offline-test"},
        )
        assert first.event_sha256
        with pytest.raises(ValueError, match="different accounting data"):
            append_usage_event(
                session,
                campaign,
                idempotency_key=f"test:{campaign_id}:one",
                event_type="HISTORICAL_IMPORT",
                batch_id="batch-substituted",
                evidence_ref="different/source.json",
                evidence_sha256="b" * 64,
                details={"source": "offline-test"},
            )

    with pytest.raises(DBAPIError):
        with SessionLocal.begin() as session:
            session.execute(
                text(
                    "UPDATE model_budget_campaigns SET estimated_cost_usd = 1 "
                    "WHERE campaign_id = :campaign_id AND provider = 'OFFLINE_TEST'"
                ),
                {"campaign_id": campaign_id},
            )
    with pytest.raises(DBAPIError):
        with SessionLocal.begin() as session:
            session.execute(text("TRUNCATE TABLE model_usage_ledger_events"))
    with pytest.raises(DBAPIError):
        with SessionLocal.begin() as session:
            session.execute(text("TRUNCATE TABLE model_budget_campaigns"))


@pytest.mark.integration
def test_campaign_cap_cannot_be_reset_with_a_new_batch_and_duplicate_operation_is_blocked(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = f"voyagemind-test-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    batch_ids = [f"budget-test-{uuid4()}", f"budget-test-{uuid4()}"]
    run_ids = [uuid4(), uuid4()]
    trip_response = postgres_client.post(
        "/api/trips",
        json={"goal": "Budget campaign cross-batch test."},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    budget_settings = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "budget_batch_id": batch_ids[0],
            "max_output_tokens": 10,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "campaign-test-v1",
        }
    )
    try:
        with SessionLocal() as session:
            session.add(
                ModelBudgetCampaign(
                    campaign_id=campaign_id,
                    provider="OPENAI_COMPATIBLE",
                    cap_usd=Decimal("0.000400"),
                    reconciliation_status="READY",
                    reserved_cost_usd=Decimal("0"),
                    estimated_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    input_tokens=0,
                    output_tokens=0,
                )
            )
            session.commit()
        for run_id, batch_id in zip(run_ids, batch_ids, strict=True):
            _persist_budget_test_run(run_id, trip_id, batch_id)

        operation_key = "a" * 64
        first_attempt = reserve_model_call(
            run_id=run_ids[0],
            settings=budget_settings,
            call_kind="stable-operation",
            input_token_estimate=1,
            operation_key=operation_key,
        )
        with pytest.raises(ModelBudgetError, match="already has a persisted attempt"):
            reserve_model_call(
                run_id=run_ids[0],
                settings=budget_settings,
                call_kind="stable-operation",
                input_token_estimate=1,
                operation_key=operation_key,
            )
        settle_model_call(first_attempt, (10, 20), provider_request_id="req-budget-campaign-test")

        second_settings = budget_settings.model_copy(update={"budget_batch_id": batch_ids[1]})
        with pytest.raises(ModelBudgetError, match="project-wide provider USD cap"):
            reserve_model_call(
                run_id=run_ids[1],
                settings=second_settings,
                call_kind="different-batch-operation",
                input_token_estimate=1,
            )

        with SessionLocal() as session:
            campaign = session.get(
                ModelBudgetCampaign,
                {"campaign_id": campaign_id, "provider": "OPENAI_COMPATIBLE"},
            )
            events = session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == campaign_id,
                    ModelUsageLedgerEvent.provider == "OPENAI_COMPATIBLE",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            ).all()
            assert campaign is not None and campaign.estimated_cost_usd == Decimal("0.000300")
            assert campaign.reserved_cost_usd == Decimal("0")
            assert verify_usage_ledger_chain(events)
    finally:
        _cleanup_budget_test_records(run_ids, batch_ids, trip_id)


@pytest.mark.integration
def test_actual_cost_overrun_is_persisted_and_freezes_campaign(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = f"voyagemind-test-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    batch_id = f"budget-test-{uuid4()}"
    run_id = uuid4()
    trip_response = postgres_client.post(
        "/api/trips",
        json={"goal": "Budget campaign actual-cost overrun test."},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    budget_settings = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "budget_batch_id": batch_id,
            "max_output_tokens": 10,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "campaign-overrun-test-v1",
        }
    )
    try:
        with SessionLocal() as session:
            session.add(
                ModelBudgetCampaign(
                    campaign_id=campaign_id,
                    provider="OPENAI_COMPATIBLE",
                    cap_usd=Decimal("0.000400"),
                    reconciliation_status="READY",
                    reserved_cost_usd=Decimal("0"),
                    estimated_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    input_tokens=0,
                    output_tokens=0,
                )
            )
            session.commit()
        _persist_budget_test_run(run_id, trip_id, batch_id)
        attempt_id = reserve_model_call(
            run_id=run_id,
            settings=budget_settings,
            call_kind="overrun-test",
            input_token_estimate=1,
        )
        settle_model_call(attempt_id, (100, 100), provider_response_id="resp-budget-overrun-test")
        with SessionLocal() as session:
            campaign = session.get(
                ModelBudgetCampaign,
                {"campaign_id": campaign_id, "provider": "OPENAI_COMPATIBLE"},
            )
            attempt = session.get(ModelCallAttempt, attempt_id)
            event = session.scalar(
                select(ModelUsageLedgerEvent).where(
                    ModelUsageLedgerEvent.campaign_id == campaign_id,
                    ModelUsageLedgerEvent.provider == "OPENAI_COMPATIBLE",
                    ModelUsageLedgerEvent.event_type == "SETTLED",
                )
            )
            assert campaign is not None and campaign.reconciliation_status == "OVERSPENT"
            assert campaign.estimated_cost_usd == Decimal("0.002000")
            assert (
                attempt is not None and attempt.provider_response_id == "resp-budget-overrun-test"
            )
            assert event is not None and event.details_json["campaign_over_cap"] is True
    finally:
        _cleanup_budget_test_records([run_id], [batch_id], trip_id)


@pytest.mark.integration
def test_project_budget_campaign_lock_serializes_reservations_across_runs_and_batches(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = f"voyagemind-cross-run-concurrency-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    trip_response = postgres_client.post(
        "/api/trips",
        json={"goal": "Cross-run project budget serialization test."},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    run_ids = [uuid4() for _ in range(8)]
    batch_ids = [f"cross-run-budget-{uuid4()}" for _ in run_ids]
    base_settings = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "max_output_tokens": 100,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "cross-run-campaign-lock-v1",
        }
    )
    with SessionLocal() as session:
        session.add(
            ModelBudgetCampaign(
                campaign_id=campaign_id,
                provider="OPENAI_COMPATIBLE",
                cap_usd=Decimal("0.002526"),
                reconciliation_status="READY",
                reserved_cost_usd=Decimal("0"),
                estimated_cost_usd=Decimal("0"),
                unknown_cost_usd=Decimal("0"),
                input_tokens=0,
                output_tokens=0,
            )
        )
        session.commit()
    for run_id, batch_id in zip(run_ids, batch_ids, strict=True):
        _persist_budget_test_run(run_id, trip_id, batch_id)

    def reserve_one(index: int):
        try:
            return reserve_model_call(
                run_id=run_ids[index],
                settings=base_settings.model_copy(update={"budget_batch_id": batch_ids[index]}),
                call_kind="cross-run-concurrency",
                input_token_estimate=1,
                operation_key=f"{index:064d}",
            )
        except ModelBudgetError:
            return None

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            attempts = [value for value in pool.map(reserve_one, range(8)) if value is not None]
        assert len(attempts) == 2
        with SessionLocal() as session:
            campaign = session.get(
                ModelBudgetCampaign,
                {"campaign_id": campaign_id, "provider": "OPENAI_COMPATIBLE"},
            )
            events = session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == campaign_id,
                    ModelUsageLedgerEvent.provider == "OPENAI_COMPATIBLE",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            ).all()
            assert campaign is not None
            assert campaign.reserved_cost_usd == Decimal("0.002526")
            assert len(events) == 2
            assert verify_usage_ledger_chain(events)
    finally:
        _cleanup_budget_test_records(run_ids, batch_ids, trip_id)


@pytest.mark.integration
def test_reused_provider_request_id_cannot_be_settled_twice(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = f"voyagemind-request-id-dedup-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    batch_ids = [f"duplicate-request-{uuid4()}", f"duplicate-request-{uuid4()}"]
    run_ids = [uuid4(), uuid4()]
    trip_response = postgres_client.post(
        "/api/trips",
        json={"goal": "Duplicate provider request id settlement test."},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    settings_for_test = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "max_output_tokens": 10,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "duplicate-request-id-v1",
            "budget_batch_id": batch_ids[0],
        }
    )
    try:
        with SessionLocal() as session:
            session.add(
                ModelBudgetCampaign(
                    campaign_id=campaign_id,
                    provider="OPENAI_COMPATIBLE",
                    cap_usd=Decimal("1"),
                    reconciliation_status="READY",
                )
            )
            session.commit()
        for run_id, batch_id in zip(run_ids, batch_ids, strict=True):
            _persist_budget_test_run(run_id, trip_id, batch_id)
        first = reserve_model_call(
            run_id=run_ids[0],
            settings=settings_for_test,
            call_kind="provider-request-dedup",
            input_token_estimate=1,
        )
        second = reserve_model_call(
            run_id=run_ids[1],
            settings=settings_for_test.model_copy(update={"budget_batch_id": batch_ids[1]}),
            call_kind="provider-request-dedup",
            input_token_estimate=1,
        )
        request_id = "req-duplicate-request-id-test"
        settle_model_call(first, (10, 20), provider_request_id=request_id)
        with pytest.raises(IntegrityError):
            settle_model_call(second, (10, 20), provider_request_id=request_id)
        for run_id in run_ids:
            mark_reserved_calls_unknown(run_id)

        with SessionLocal() as session:
            attempts = session.scalars(
                select(ModelCallAttempt).where(ModelCallAttempt.run_id.in_(run_ids))
            ).all()
            events = session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == campaign_id,
                    ModelUsageLedgerEvent.provider == "OPENAI_COMPATIBLE",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            ).all()
            assert sorted(attempt.status for attempt in attempts) == ["ESTIMATED", "UNKNOWN"]
            assert sum(event.event_type == "SETTLED" for event in events) == 1
            assert sum(event.event_type == "USAGE_UNKNOWN" for event in events) == 1
            assert verify_usage_ledger_chain(events)
    finally:
        _cleanup_budget_test_records(run_ids, batch_ids, trip_id)


@pytest.mark.integration
def test_postgres_trip_run_checkpoint_sse_memory_and_evaluation(
    postgres_client: TestClient,
) -> None:
    client = postgres_client
    trip_payload = {
        "goal": "Plan three days from Auckland to Rotorua under NZD 3,000.",
        "origin": "Auckland",
        "destination": "Rotorua",
        "start_date": date(2027, 1, 10).isoformat(),
        "end_date": date(2027, 1, 12).isoformat(),
        "travellers": 1,
        "currency": "NZD",
        "budget_total_minor": 300_000,
        "transportation": "driving",
        "max_daily_driving_minutes": 240,
        "must_visit": ["Rotorua"],
    }
    trip = client.post("/api/trips", json=trip_payload)
    assert trip.status_code == 201, trip.text
    trip_id = trip.json()["id"]

    run_response = client.post(f"/api/trips/{trip_id}/plan")
    assert run_response.status_code == 202, run_response.text
    run_id = run_response.json()["id"]
    run = _terminal_response(client, f"/api/runs/{run_id}")
    assert run.status_code == 200, run.text
    run_data = run.json()
    assert run_data["status"] == "completed"
    assert run_data["tool_call_count"] >= 3
    assert run_data["input_tokens"] is None
    assert run_data["estimated_cost_usd"] is None
    assert run_data["final_result"]["itinerary"]["days"][0]["accommodation"]
    assert run_data["validation"]
    assert all(item["passed"] for item in run_data["validation"])

    trip_data = client.get(f"/api/trips/{trip_id}").json()
    assert trip_data["status"] == "planned"
    assert trip_data["itinerary"]["total_budget_minor"] == sum(
        day["estimated_budget_minor"] for day in trip_data["itinerary"]["days"]
    )
    revisions = client.get(f"/api/trips/{trip_id}/revisions").json()
    assert revisions[0]["revision_number"] == 1
    assert revisions[0]["itinerary"] is not None

    events = client.get(f"/api/runs/{run_id}/events?after=0")
    assert events.status_code == 200
    assert "event: tool.call" in events.text
    assert "event: validation.completed" in events.text
    event_ids = [
        int(line.removeprefix("id: "))
        for line in events.text.splitlines()
        if line.startswith("id: ")
    ]
    assert event_ids == sorted(set(event_ids))
    resumed_cursor = client.get(f"/api/runs/{run_id}/events?after={event_ids[-2]}")
    assert resumed_cursor.text
    assert all(
        int(line.removeprefix("id: ")) > event_ids[-2]
        for line in resumed_cursor.text.splitlines()
        if line.startswith("id: ")
    )

    with psycopg.connect(
        _checkpoint_dsn(settings.database_connection_url),
        autocommit=True,
        row_factory=dict_row,
    ) as connection:
        graph = build_graph(checkpointer=PostgresSaver(connection))
        state = graph.get_state({"configurable": {"thread_id": run_id}})
        assert state.values["status"] == "completed"
        assert state.values["run_id"] == run_id

    trace = _checkpoint_message_trace(UUID(run_id))
    observed_indexes = [
        index for index, item in enumerate(trace) if item.get("kind") == "tool_observation"
    ]
    assert observed_indexes
    assert all(_has_subsequent_model_action(trace, index) for index in observed_indexes)

    resume_thread_id = f"resume-{run_id}"
    resume_request = TripRequest.model_validate(trip_data["request"])
    paused = run_graph(
        resume_thread_id,
        trip_id,
        resume_request,
        lambda *_: None,
        lambda: True,
        settings,
    )
    assert paused["status"] == "cancelled"
    resumed = run_graph(
        resume_thread_id,
        trip_id,
        resume_request,
        lambda *_: None,
        lambda: False,
        settings,
        resume=True,
    )
    assert resumed["status"] == "completed"

    preference = client.put(
        "/api/preferences",
        json={
            "key": "preferred_currency",
            "value": "AUD",
            "source_type": "CONFIRMED_LONG_TERM_MEMORY",
            "active": True,
        },
    )
    assert preference.status_code == 200
    assert any(row["key"] == "preferred_currency" for row in client.get("/api/preferences").json())

    place = client.post(
        "/api/saved-places",
        json={"city": "Wānaka", "tags": ["lakes"], "preference_type": "PREFERRED"},
    )
    assert place.status_code == 201, place.text
    assert any(row["place_id"] == "wanaka" for row in client.get("/api/saved-places").json())

    patch = client.patch(f"/api/trips/{trip_id}", json={"budget_total_minor": 400_000})
    assert patch.status_code == 200, patch.text
    assert patch.json()["current_revision"] == 2
    assert len(client.get(f"/api/trips/{trip_id}/revisions").json()) == 2

    evaluation = client.post(
        "/api/evaluations",
        json={"dataset_version": "nz-reference-v1", "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE"},
    )
    assert evaluation.status_code == 202, evaluation.text
    evaluation_result = _terminal_response(client, f"/api/evaluations/{evaluation.json()['id']}")
    assert evaluation_result.status_code == 200
    assert evaluation_result.json()["status"] == "completed"
    assert evaluation_result.json()["summary"]["scenario_count"] == 30
    assert len(evaluation_result.json()["results"]) == 30
    assert len(evaluation_result.json()["summary"]["dataset_sha256"]) == 64
    assert (
        evaluation_result.json()["summary"]["token_usage"]
        == "not available in fixture and deterministic modes"
    )

    fixture_evaluation = client.post(
        "/api/evaluations",
        json={"dataset_version": "nz-reference-v1", "strategy": "LANGGRAPH_FIXTURE_AGENT"},
    )
    assert fixture_evaluation.status_code == 202, fixture_evaluation.text
    fixture_result = _terminal_response(
        client, f"/api/evaluations/{fixture_evaluation.json()['id']}"
    )
    assert fixture_result.status_code == 200
    fixture_data = fixture_result.json()
    assert fixture_data["status"] == "completed", fixture_data.get("failure_reason")
    assert fixture_data["summary"]["strategy"] == "LANGGRAPH_FIXTURE_AGENT"
    assert fixture_data["summary"]["model_provider"] == "FIXTURE_MODEL"
    assert fixture_data["summary"]["scenario_count"] == 30
    assert fixture_data["summary"]["replanning_success_rate"] == 1.0

    research_evaluation = client.post(
        "/api/evaluations",
        json={
            "dataset_version": "planning-research-v1",
            "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
        },
    )
    assert research_evaluation.status_code == 202, research_evaluation.text
    research_result = _terminal_response(
        client, f"/api/evaluations/{research_evaluation.json()['id']}"
    )
    assert research_result.status_code == 200
    research_data = research_result.json()
    assert research_data["status"] == "completed", research_data.get("failure_reason")
    assert research_data["summary"]["scenario_count"] == 72
    assert len(research_data["results"]) == 72
    assert research_data["summary"]["dataset_sha256"] == (
        "7bb1f57235ce7e307d38e9728b54e3f1c246085c7b125e13a40357cca90d519b"
    )
    assert research_data["summary"]["dataset_split_counts"] == {
        "development": 24,
        "held_out_test": 24,
        "validation": 24,
    }
    assert research_data["summary"]["live_model_validation"] == "NOT_TESTED"

    fixture_research_evaluation = client.post(
        "/api/evaluations",
        json={
            "dataset_version": "planning-research-v1",
            "strategy": "LANGGRAPH_FIXTURE_AGENT",
        },
    )
    assert fixture_research_evaluation.status_code == 202, fixture_research_evaluation.text
    fixture_research_result = _terminal_response(
        client, f"/api/evaluations/{fixture_research_evaluation.json()['id']}"
    )
    assert fixture_research_result.status_code == 200
    fixture_research_data = fixture_research_result.json()
    assert fixture_research_data["status"] == "completed", fixture_research_data.get(
        "failure_reason"
    )
    assert fixture_research_data["summary"]["scenario_count"] == 72
    assert len(fixture_research_data["results"]) == 72
    assert (
        fixture_research_data["summary"]["dataset_sha256"]
        == research_data["summary"]["dataset_sha256"]
    )
    assert fixture_research_data["summary"]["task_success_rate"] == 1.0
    assert fixture_research_data["summary"]["expected_tool_recovery_accuracy"] == 1.0
    assert fixture_research_data["summary"]["unverified_constraint_preservation_rate"] == 1.0
    assert fixture_research_data["summary"]["replanning_success_rate"] == 1.0
    assert fixture_research_data["summary"]["insufficient_data_detection_rate"] == 1.0
    assert fixture_data["summary"]["tool_recovery_rate"] == 1.0
    recovery_rows = [
        row for row in fixture_data["results"] if row["scenario_id"].startswith("recovery-")
    ]
    assert len(recovery_rows) == 3
    assert all(row["success"] and row["metrics"]["tool_call_count"] >= 4 for row in recovery_rows)
    assert all(row["metrics"]["task_success"] for row in fixture_data["results"])

    parallel_evaluation = client.post(
        "/api/evaluations",
        json={
            "dataset_version": "planning-research-v1",
            "strategy": "MULTI_AGENT_PARALLEL_RESEARCH",
        },
    )
    assert parallel_evaluation.status_code == 202, parallel_evaluation.text
    parallel_result = _terminal_response(
        client, f"/api/evaluations/{parallel_evaluation.json()['id']}"
    )
    assert parallel_result.status_code == 200
    parallel_data = parallel_result.json()
    assert parallel_data["status"] == "completed", parallel_data.get("failure_reason")
    assert parallel_data["summary"]["scenario_count"] == 72
    assert parallel_data["summary"]["dataset_sha256"] == research_data["summary"]["dataset_sha256"]
    assert parallel_data["summary"]["total_model_call_count"] == 0
    assert (
        parallel_data["summary"]["shared_budget_per_scenario"]["workers_share_one_ledger"] is True
    )
    assert parallel_data["summary"]["shared_batch_budget"]["workers_share_one_ledger"] is True
    assert (
        parallel_data["summary"]["shared_batch_budget"]["tool_call_count"]
        == parallel_data["summary"]["total_tool_call_count"]
    )
    assert (
        parallel_data["summary"]["shared_batch_budget"]["agent_call_count"]
        == parallel_data["summary"]["total_agent_call_count"]
    )
    assert len(parallel_data["results"]) == 72
    assert all(
        row["metrics"]["model_call_count"] == 0
        and row["metrics"]["tool_call_count"] <= 8
        and row["metrics"]["agent_call_count"] <= 24
        for row in parallel_data["results"]
    )

    v2_run_ids = []
    for strategy in ("DETERMINISTIC_OR_TOOLS_BASELINE", "LANGGRAPH_FIXTURE_AGENT"):
        v2_evaluation = client.post(
            "/api/evaluations",
            json={
                "dataset_version": "planning-research-v2",
                "strategy": strategy,
                "configuration": {"selected_split": "VALIDATION"},
            },
        )
        assert v2_evaluation.status_code == 202, v2_evaluation.text
        v2_run_id = v2_evaluation.json()["id"]
        v2_run_ids.append(v2_run_id)
        v2_result = _terminal_response(client, f"/api/evaluations/{v2_run_id}")
        assert v2_result.status_code == 200, v2_result.text
        v2_data = v2_result.json()
        assert v2_data["status"] == "completed", v2_data.get("failure_reason")
        assert v2_data["manifest"]["configuration"]["selected_split"] == "VALIDATION"
        assert v2_data["summary"]["selected_split"] == "VALIDATION"
        assert v2_data["summary"]["selected_scenario_count"] == 34
        assert v2_data["summary"]["scored_scenario_count"] == 26
        assert v2_data["summary"]["not_tested_scenario_count"] == 8
        assert v2_data["summary"]["known_limitations"]
        assert v2_data["manifest"]["executed"]["known_limitations"]
        assert len(v2_data["results"]) == 34
        fixture_row = next(
            row for row in v2_data["results"] if row["metrics"].get("scorable_offline")
        )
        assert (
            fixture_row["metrics"]["trajectory"]["task"]["scenario_id"]
            == fixture_row["scenario_id"]
        )
        assert fixture_row["metrics"]["trajectory"]["agent_configuration"]["strategy"] == strategy
        assert fixture_row["metrics"]["trajectory"]["state_transitions"]

        json_export = client.get(f"/api/evaluations/{v2_run_id}/export.json")
        assert json_export.status_code == 200
        assert json_export.json()["manifest"]["configuration"]["selected_split"] == "VALIDATION"
        assert len(json_export.json()["results"]) == 34
        csv_export = client.get(f"/api/evaluations/{v2_run_id}/export.csv")
        assert csv_export.status_code == 200
        assert "dataset_sha256" in csv_export.text.splitlines()[0]
        assert len(csv_export.text.splitlines()) == 35

    paired_comparison = client.post("/api/evaluations/compare", json={"run_ids": v2_run_ids})
    assert paired_comparison.status_code == 200, paired_comparison.text
    paired_data = paired_comparison.json()
    assert paired_data["dataset_version"] == "planning-research-v2"
    assert paired_data["scenario_count"] == 26
    assert paired_data["comparisons_to_first_run"][0]["total_scenario_count"] == 34

    different_split = client.post(
        "/api/evaluations",
        json={
            "dataset_version": "planning-research-v2",
            "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
            "configuration": {"selected_split": "DEVELOPMENT"},
        },
    )
    assert different_split.status_code == 202, different_split.text
    _terminal_response(client, f"/api/evaluations/{different_split.json()['id']}")
    different_split_compare = client.post(
        "/api/evaluations/compare",
        json={"run_ids": [v2_run_ids[0], different_split.json()["id"]]},
    )
    assert different_split_compare.status_code == 422
    assert "same non-empty scorable scenario set" in different_split_compare.json()["detail"]

    # A new request/session reads persisted JSONB state rather than process memory.
    assert client.get(f"/api/trips/{trip_id}").json()["current_revision"] == 2


@pytest.mark.integration
def test_model_budget_reservations_are_atomic_and_resume_holds_unknown_usage(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = postgres_client
    batch_id = f"budget-test-{uuid4()}"
    campaign_id = f"voyagemind-test-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    trip_response = client.post(
        "/api/trips",
        json={"goal": "Budget ledger concurrency test for a short local fixture trip."},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    run_id = uuid4()
    run_cap = Decimal("0.002526")
    rate = Decimal("10")
    budget_settings = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": run_cap,
            "max_batch_cost_usd": run_cap,
            "budget_batch_id": batch_id,
            "max_output_tokens": 100,
            "model_input_usd_per_million_tokens": rate,
            "model_output_usd_per_million_tokens": rate,
            "model_pricing_version": "budget-test-v1",
        }
    )

    try:
        with SessionLocal() as session:
            session.add(
                ModelBudgetCampaign(
                    campaign_id=campaign_id,
                    provider="OPENAI_COMPATIBLE",
                    cap_usd=Decimal("1"),
                    reserved_cost_usd=Decimal("0"),
                    estimated_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    input_tokens=0,
                    output_tokens=0,
                    reconciliation_status="READY",
                )
            )
            session.add(
                AgentRun(
                    id=run_id,
                    trip_id=trip_id,
                    trip_revision=1,
                    strategy="BUDGET_LEDGER_TEST",
                    model_provider="OPENAI_COMPATIBLE",
                    model_name="offline-budget-test-model",
                    status="cancelled",
                    tool_call_count=0,
                    input_tokens=0,
                    output_tokens=0,
                    estimated_cost_usd=Decimal("0"),
                    model_budget_cap_usd=run_cap,
                    reserved_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    budget_batch_id=batch_id,
                )
            )
            session.commit()

        def reserve_one(_: int):
            try:
                return reserve_model_call(
                    run_id=run_id,
                    settings=budget_settings,
                    call_kind="concurrency-test",
                    input_token_estimate=1,
                )
            except ModelBudgetError:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            successful_attempts = [
                value for value in pool.map(reserve_one, range(8)) if value is not None
            ]

        assert len(successful_attempts) == 2
        response_evidence, evidence_sha256 = record_model_response_evidence(
            successful_attempts[0],
            {"visible_content": "response persisted", "api_key": "must-not-persist"},
            provider_request_id="req-offline-integration-correlation",
        )
        settle_model_call(
            successful_attempts[0],
            (10, 20),
            provider_request_id="req-offline-integration-correlation",
            response_evidence_sha256=evidence_sha256,
        )
        mark_reserved_calls_unknown(run_id)
        mark_reserved_calls_unknown(run_id)

        with SessionLocal() as session:
            run = session.get(AgentRun, run_id)
            batch = session.get(ModelBudgetBatch, batch_id)
            campaign = session.get(
                ModelBudgetCampaign,
                {"campaign_id": campaign_id, "provider": "OPENAI_COMPATIBLE"},
            )
            attempts = session.scalars(
                select(ModelCallAttempt).where(ModelCallAttempt.run_id == run_id)
            ).all()
            events = session.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id)).all()
            assert run is not None and batch is not None and campaign is not None
            assert run.input_tokens == 10
            assert run.output_tokens == 20
            assert run.estimated_cost_usd == Decimal("0.000300")
            assert run.reserved_cost_usd == Decimal("0")
            assert run.unknown_cost_usd == Decimal("0.001263")
            assert batch.estimated_cost_usd == Decimal("0.000300")
            assert batch.unknown_cost_usd == Decimal("0.001263")
            assert campaign.reserved_cost_usd == Decimal("0")
            assert campaign.estimated_cost_usd == Decimal("0.000300")
            assert campaign.unknown_cost_usd == Decimal("0.001263")
            assert {attempt.status for attempt in attempts} == {"ESTIMATED", "UNKNOWN"}
            request_ids = [
                event.data_json.get("provider_request_id")
                for event in events
                if event.event_type == "model.call.estimated"
            ]
            assert request_ids == ["req-offline-integration-correlation"]
            assert (
                next(
                    attempt for attempt in attempts if attempt.status == "ESTIMATED"
                ).provider_request_id
                == request_ids[0]
            )
            assert next(
                attempt for attempt in attempts if attempt.status == "ESTIMATED"
            ).response_evidence_json == {
                "visible_content": "response persisted",
                "api_key": "[REDACTED]",
            }
            evidence_attempt = next(
                attempt for attempt in attempts if attempt.status == "ESTIMATED"
            )
            assert evidence_attempt.response_evidence_sha256 == evidence_sha256
            assert verify_model_response_evidence(evidence_attempt)
            settled_event = session.scalar(
                select(ModelUsageLedgerEvent).where(
                    ModelUsageLedgerEvent.attempt_id == evidence_attempt.id,
                    ModelUsageLedgerEvent.event_type == "SETTLED",
                )
            )
            assert settled_event is not None and settled_event.evidence_sha256 == evidence_sha256

        with pytest.raises(DBAPIError):
            with SessionLocal.begin() as session:
                session.execute(
                    text(
                        "UPDATE model_call_attempts SET response_evidence_json = '{\"changed\": true}'::jsonb "
                        "WHERE id = :attempt_id"
                    ),
                    {"attempt_id": str(successful_attempts[0])},
                )

        with pytest.raises(ModelBudgetError):
            reserve_model_call(
                run_id=run_id,
                settings=budget_settings,
                call_kind="over-cap-test",
                input_token_estimate=1,
            )

        run_detail = client.get(f"/api/runs/{run_id}")
        assert run_detail.status_code == 200, run_detail.text
        assert run_detail.json()["cost_status"] == "UNKNOWN"
        assert {call["status"] for call in run_detail.json()["model_calls"]} == {
            "ESTIMATED",
            "UNKNOWN",
        }
    finally:
        with SessionLocal() as session:
            session.execute(delete(ModelCallAttempt).where(ModelCallAttempt.run_id == run_id))
            session.execute(delete(AgentEvent).where(AgentEvent.run_id == run_id))
            session.execute(delete(ModelBudgetBatch).where(ModelBudgetBatch.batch_id == batch_id))
            session.execute(delete(AgentRun).where(AgentRun.id == run_id))
            session.execute(delete(Trip).where(Trip.id == trip_id))
            session.commit()


@pytest.mark.integration
def test_model_budget_blocks_a_campaign_with_an_invalid_usage_hash(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = postgres_client
    campaign_id = f"voyagemind-ledger-integrity-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    batch_id = f"budget-integrity-{uuid4()}"
    trip_response = client.post("/api/trips", json={"goal": "Offline ledger integrity guard test."})
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    run_id = uuid4()
    budget_settings = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "budget_batch_id": batch_id,
            "max_output_tokens": 10,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "ledger-integrity-test-v1",
        }
    )
    with SessionLocal() as session:
        session.add(
            ModelBudgetCampaign(
                campaign_id=campaign_id,
                provider="OPENAI_COMPATIBLE",
                cap_usd=Decimal("1"),
                reconciliation_status="READY",
            )
        )
        session.add(
            AgentRun(
                id=run_id,
                trip_id=trip_id,
                trip_revision=1,
                strategy="LEDGER_INTEGRITY_TEST",
                model_provider="OPENAI_COMPATIBLE",
                model_name="offline-integrity-test-model",
                status="cancelled",
                tool_call_count=0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=Decimal("0"),
                model_budget_cap_usd=Decimal("1"),
                reserved_cost_usd=Decimal("0"),
                unknown_cost_usd=Decimal("0"),
                budget_batch_id=batch_id,
            )
        )
        session.add(
            ModelUsageLedgerEvent(
                idempotency_key=f"corrupt-ledger-event-{uuid4()}",
                campaign_id=campaign_id,
                provider="OPENAI_COMPATIBLE",
                event_sequence=1,
                event_type="HISTORICAL_IMPORT",
                reserved_delta_usd=Decimal("0"),
                estimated_delta_usd=Decimal("0"),
                unknown_delta_usd=Decimal("0"),
                previous_event_sha256=None,
                event_sha256="0" * 64,
                details_json={},
            )
        )
        session.commit()

    with pytest.raises(ModelBudgetError, match="ledger failed integrity verification"):
        reserve_model_call(
            run_id=run_id,
            settings=budget_settings,
            call_kind="must-be-blocked",
            input_token_estimate=1,
        )

    with SessionLocal() as session:
        assert session.get(ModelBudgetBatch, batch_id) is None
        assert (
            session.scalar(select(ModelCallAttempt.id).where(ModelCallAttempt.run_id == run_id))
            is None
        )
        run = session.get(AgentRun, run_id)
        assert run is not None and run.reserved_cost_usd == Decimal("0")
    with SessionLocal.begin() as session:
        session.execute(delete(AgentRun).where(AgentRun.id == run_id))
        session.execute(delete(Trip).where(Trip.id == trip_id))


@pytest.mark.integration
def test_postgres_layered_memory_crud_context_override_and_offline_evaluation(
    postgres_client: TestClient,
) -> None:
    client = postgres_client
    response = client.post(
        "/api/memory/entries",
        json={
            "memory_type": "SEMANTIC",
            "key": "preferred_transportation",
            "value": "driving",
            "confidence": 0.93,
            "provenance": "USER_CONFIRMED",
            "user_confirmed": True,
            "enabled": True,
            "source_ref": "integration-test",
            "tags": ["road trip", "car"],
        },
    )
    assert response.status_code == 201, response.text
    memory_id = UUID(response.json()["id"])

    try:
        entry = client.get(f"/api/memory/entries/{memory_id}")
        assert entry.status_code == 200
        assert entry.json()["confidence"] == 0.93
        assert entry.json()["provenance"] == "USER_CONFIRMED"
        assert entry.json()["user_confirmed"] is True

        listing = client.get("/api/memory/entries?memory_type=SEMANTIC&include_disabled=false")
        assert any(row["id"] == str(memory_id) for row in listing.json())

        preview = client.post(
            "/api/memory/context-preview",
            json={
                "goal": "Use public transit for the current city trip.",
                "current_request": {
                    "transportation": "public_transit",
                    "budget_total_minor": 100000,
                },
                "requested_preference_keys": ["preferred_transportation"],
                "memory_strategy": "HYBRID_MEMORY",
                "context_strategy": "STRUCTURED_COMPRESSION",
                "permissions": {"may_book": False},
                "tool_sources": [{"tool": "route_lookup", "data_mode": "SIMULATED_DATA"}],
                "task_state": {"status": "planning"},
            },
        )
        assert preview.status_code == 200, preview.text
        assert (
            preview.json()["effective_preferences"]["preferred_transportation"] == "public_transit"
        )
        assert preview.json()["context"]["memories"] == []
        assert all(preview.json()["preservation"].values())

        disabled = client.patch(f"/api/memory/entries/{memory_id}", json={"enabled": False})
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False
        assert client.get(f"/api/memory/entries/{memory_id}").json()["enabled"] is False

        evaluation = client.post("/api/memory/evaluate")
        assert evaluation.status_code == 200, evaluation.text
        assert evaluation.json()["dataset_version"] == "memory-context-v1"
        assert evaluation.json()["dataset_scenario_count"] == 8
        assert evaluation.json()["model_call_count"] == 0
        assert evaluation.json()["live_model_validation"] == "NOT_TESTED"

        deleted = client.delete(f"/api/memory/entries/{memory_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/memory/entries/{memory_id}").status_code == 404
    finally:
        with SessionLocal() as session:
            record = session.get(MemoryRecord, memory_id)
            if record:
                session.delete(record)
                session.commit()


@pytest.mark.integration
def test_postgres_multi_agent_strategy_runs_through_trip_api_and_sse(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "model_provider", "FIXTURE_MODEL")
    monkeypatch.setattr(settings, "model_name", "fixture-nz-travel-v1")
    client = postgres_client
    trip_response = client.post(
        "/api/trips",
        json={
            "goal": "Plan two days from Auckland to Rotorua within the supplied dates and budget.",
            "origin": "Auckland",
            "destination": "Rotorua",
            "start_date": date(2027, 1, 10).isoformat(),
            "end_date": date(2027, 1, 11).isoformat(),
            "travellers": 1,
            "currency": "NZD",
            "budget_total_minor": 300_000,
            "transportation": "driving",
            "planning_strategy": "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        },
    )
    assert trip_response.status_code == 201, trip_response.text
    trip_id = UUID(trip_response.json()["id"])
    run_id: UUID | None = None

    try:
        run_response = client.post(f"/api/trips/{trip_id}/plan")
        assert run_response.status_code == 202, run_response.text
        run_id = UUID(run_response.json()["id"])
        run_detail = _terminal_response(client, f"/api/runs/{run_id}")
        assert run_detail.status_code == 200, run_detail.text
        payload = run_detail.json()
        assert payload["status"] == "completed", payload.get("failure_reason")
        assert payload["strategy"] == "MULTI_AGENT_SEQUENTIAL_SPECIALISTS"
        assert payload["fixture_mode"] is True
        assert len(payload["final_result"]["worker_results"]) == 3
        assert payload["final_result"]["agent_call_count"] == 6
        assert payload["validation"]
        assert all(item["passed"] for item in payload["validation"])
        assert payload["tool_calls"]
        assert {call["name"] for call in payload["tool_calls"]} >= {
            "search_places",
            "get_route_options",
        }
        events = client.get(f"/api/runs/{run_id}/events?after=0")
        assert events.status_code == 200
        assert "event: agent.node.completed" in events.text
        assert "event: tool.call" in events.text
        assert "independent_validation" in events.text
    finally:
        if run_id is not None:
            with SessionLocal() as session:
                session.execute(delete(ToolCallRecord).where(ToolCallRecord.run_id == run_id))
                session.execute(delete(AgentEvent).where(AgentEvent.run_id == run_id))
                session.execute(delete(AgentRun).where(AgentRun.id == run_id))
                session.execute(delete(Trip).where(Trip.id == trip_id))
                session.commit()
        else:
            with SessionLocal() as session:
                session.execute(delete(Trip).where(Trip.id == trip_id))
                session.commit()


def _create_revision_test_trip(client: TestClient) -> str:
    response = client.post(
        "/api/trips",
        json={
            "goal": "Plan three days from Auckland to Rotorua.",
            "origin": "Auckland",
            "destination": "Rotorua",
            "start_date": "2027-01-10",
            "end_date": "2027-01-12",
            "currency": "NZD",
            "budget_total_minor": 300_000,
            "transportation": "driving",
            "max_daily_driving_minutes": 240,
            "must_visit": ["Rotorua"],
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.integration
def test_concurrent_plan_requests_share_the_active_run(
    paused_dispatch: None,
    postgres_client: TestClient,
) -> None:
    trip_id = _create_revision_test_trip(postgres_client)

    def plan():
        response = postgres_client.post(f"/api/trips/{trip_id}/plan")
        assert response.status_code == 202
        return response.json()["id"]

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(plan)
        second = workers.submit(plan)
        run_id = first.result()
        assert second.result() == run_id
    with SessionLocal() as session:
        assert list(
            session.scalars(select(AgentRun.id).where(AgentRun.trip_id == UUID(trip_id)))
        ) == [UUID(run_id)]
    with ThreadPoolExecutor(max_workers=4) as workers:
        claims = list(workers.map(lambda _: claim_next(AgentRun, run_id=UUID(run_id)), range(4)))
    (active_claim,) = (claim for claim in claims if claim is not None)
    execute_claim(active_claim)
    execute_claim(active_claim)
    with SessionLocal() as session:
        assert (
            len(
                session.scalars(
                    select(AgentEvent.id).where(
                        AgentEvent.run_id == UUID(run_id),
                        AgentEvent.event_type == "run.finished",
                    )
                ).all()
            )
            == 1
        )
    assert postgres_client.get(f"/api/runs/{run_id}").json()["status"] == "completed"
    assert plan() != run_id


@pytest.mark.integration
def test_sse_delivers_terminal_event_committed_during_poll(
    paused_dispatch: None,
    postgres_client: TestClient,
) -> None:
    trip_id = _create_revision_test_trip(postgres_client)
    run_id = UUID(postgres_client.post(f"/api/trips/{trip_id}/plan").json()["id"])
    with SessionLocal() as session:
        cursor = session.scalar(select(AgentEvent.id).where(AgentEvent.run_id == run_id))
    assert cursor is not None

    committed = False

    def finish_during_poll(_conn, _cursor, statement, _parameters, _context, _executemany):
        nonlocal committed
        if committed or "FROM agent_events" not in statement or not statement.startswith("SELECT"):
            return
        committed = True
        with SessionLocal.begin() as writer:
            run = writer.get(AgentRun, run_id)
            assert run is not None
            run.status = "completed"
            writer.add(
                AgentEvent(
                    run_id=run_id,
                    event_type="run.finished",
                    node="runtime",
                    message="Run completed.",
                    data_json={"status": "completed"},
                )
            )

    event.listen(engine, "after_cursor_execute", finish_during_poll)
    try:
        response = postgres_client.get(
            f"/api/runs/{run_id}/events",
            headers={"Last-Event-ID": str(cursor)},
        )
    finally:
        event.remove(engine, "after_cursor_execute", finish_during_poll)
    assert committed and response.status_code == 200
    assert "event: run.finished" in response.text
    assert "event: run.queued" not in response.text


@pytest.mark.integration
def test_live_observation_error_finalizes_the_run(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.execution import planning as services

    def broken_observations(_request):
        raise RuntimeError("unexpected internal details")

    monkeypatch.setattr(services, "collect_live_planning_observations", broken_observations)
    trip_id = _create_revision_test_trip(postgres_client)
    started = postgres_client.post(f"/api/trips/{trip_id}/plan")
    assert started.status_code == 202
    run_id = started.json()["id"]
    _deliver_agent(run_id)
    run = _terminal_response(postgres_client, f"/api/runs/{run_id}").json()
    assert run["status"] == "failed"
    assert "unexpected internal details" not in run["failure_reason"]
    assert postgres_client.get(f"/api/trips/{trip_id}").json()["status"] == "needs_attention"
    assert "event: run.failed" in postgres_client.get(f"/api/runs/{run_id}/events").text


@pytest.mark.integration
def test_stale_run_preserves_newer_itinerary_and_terminal_event(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.execution import planning as services

    client = postgres_client
    trip_id = _create_revision_test_trip(client)
    older = client.post(f"/api/trips/{trip_id}/plan")
    assert older.status_code == 202
    older_id = older.json()["id"]
    original_run_graph = services.run_graph

    def interleave(run_id, *args, **kwargs):
        if run_id == older_id:
            newer = client.post(
                f"/api/trips/{trip_id}/replan", json={"budget_total_minor": 350_000}
            )
            assert newer.status_code == 202
            assert newer.json()["trip_revision"] == 2
            _deliver_agent(newer.json()["id"])
            assert client.get(f"/api/trips/{trip_id}").json()["status"] == "planned"
        return original_run_graph(run_id, *args, **kwargs)

    monkeypatch.setattr(services, "run_graph", interleave)
    _deliver_agent(older_id)
    current = client.get(f"/api/trips/{trip_id}").json()
    assert current["status"] == "planned"
    assert current["current_revision"] == 2
    assert current["itinerary"]
    assert client.get(f"/api/runs/{older_id}").json()["status"] == "failed"
    events = [
        json.loads(line.removeprefix("data: "))
        for line in client.get(f"/api/runs/{older_id}/events").text.splitlines()
        if line.startswith("data: ")
    ]
    assert [event["data"]["status"] for event in events if event["type"] == "run.finished"] == [
        "failed"
    ]


@pytest.mark.integration
def test_replans_create_distinct_revisions_and_stale_queued_job_skips_graph(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.execution import planning as services

    client = postgres_client
    trip_id = _create_revision_test_trip(client)
    older = client.post(f"/api/trips/{trip_id}/plan")
    assert older.status_code == 202

    def replan(patch):
        return client.post(f"/api/trips/{trip_id}/replan", json=patch)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(replan, ({"budget_total_minor": 360_000}, {"travellers": 2})))
    assert all(result.status_code == 202 for result in results)
    assert {result.json()["trip_revision"] for result in results} == {2, 3}

    def unexpected_graph(*_args, **_kwargs):
        pytest.fail("The stale queued run must stop before executing the agent graph.")

    monkeypatch.setattr(services, "run_graph", unexpected_graph)
    _deliver_agent(older.json()["id"])
    current = client.get(f"/api/trips/{trip_id}").json()
    assert current["current_revision"] == 3
    assert current["request"]["budget_total_minor"] == 360_000
    assert current["request"]["travellers"] == 2
    assert current["status"] == "draft"
    assert client.get(f"/api/runs/{older.json()['id']}").json()["status"] == "failed"


@pytest.mark.integration
def test_expired_worker_cannot_publish_after_same_revision_is_retried(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.execution import planning

    client = postgres_client
    trip_id = _create_revision_test_trip(client)
    old_id = client.post(f"/api/trips/{trip_id}/plan").json()["id"]
    original = planning.run_graph

    def interleave(run_id, *args, **kwargs):
        if run_id == old_id:
            with SessionLocal.begin() as session:
                session.execute(
                    text(
                        "UPDATE agent_runs SET lease_expires_at = clock_timestamp() - interval '1 second' WHERE id=:id"
                    ),
                    {"id": UUID(old_id)},
                )
            reconcile_expired(AgentRun)
            fresh_id = client.post(f"/api/trips/{trip_id}/plan").json()["id"]
            assert fresh_id != old_id
            _deliver_agent(fresh_id)
            planning.append_event(UUID(old_id), "test.stale_output", "fixture", "Stale output", {})
        return original(run_id, *args, **kwargs)

    monkeypatch.setattr(planning, "run_graph", interleave)
    _deliver_agent(old_id)
    old = client.get(f"/api/runs/{old_id}").json()
    assert old["status"] == "failed" and old["recovery_status"] == "interrupted"
    assert "test.stale_output" not in client.get(f"/api/runs/{old_id}/events").text
    assert client.get(f"/api/trips/{trip_id}").json()["status"] == "planned"


@pytest.mark.integration
def test_cancellation_and_research_rows_do_not_create_product_claims(
    paused_dispatch: None,
    postgres_client: TestClient,
) -> None:
    client = postgres_client
    trip_id = UUID(_create_revision_test_trip(client))
    anchor = uuid4()
    _persist_budget_test_run(anchor, trip_id, f"research-anchor-{uuid4()}")
    with SessionLocal.begin() as session:
        research = session.get(AgentRun, anchor)
        assert research is not None
        research.strategy = "DSPY_GEPA_RESEARCH"
        research.status = "queued"
    run_id = client.post(f"/api/trips/{trip_id}/plan").json()["id"]
    assert run_id != str(anchor)
    assert client.post(f"/api/runs/{run_id}/cancel").json()["status"] == "cancelled"
    assert claim_next(AgentRun, run_id=UUID(run_id)) is None
    assert claim_next(AgentRun, run_id=anchor) is None
    assert client.post(f"/api/runs/{run_id}/resume").status_code == 409
    body = {"dataset_version": "nz-reference-v1", "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE"}
    evaluation = client.post("/api/evaluations", json=body).json()
    cancelled = client.post(f"/api/evaluations/{evaluation['id']}/cancel")
    assert cancelled.status_code == 202 and cancelled.json()["status"] == "cancelled"
    assert client.get(f"/api/evaluations/{evaluation['id']}").json()["results"] == []


def _managed_budget_run(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ExecutionClaim, Settings, str]:
    trip_id = UUID(_create_revision_test_trip(postgres_client))
    run_id, batch_id, campaign_id = uuid4(), f"recovery-{uuid4()}", f"recovery-campaign-{uuid4()}"
    monkeypatch.setattr(budget_module, "CAMPAIGN_ID", campaign_id)
    budget = settings.model_copy(
        update={
            "model_provider": "OPENAI_COMPATIBLE",
            "max_cost_usd": Decimal("1"),
            "max_batch_cost_usd": Decimal("1"),
            "budget_batch_id": batch_id,
            "max_output_tokens": 10,
            "model_input_usd_per_million_tokens": Decimal("10"),
            "model_output_usd_per_million_tokens": Decimal("10"),
            "model_pricing_version": "recovery-fixture",
        }
    )
    _persist_budget_test_run(run_id, trip_id, batch_id)
    with SessionLocal.begin() as session:
        session.add(
            ModelBudgetCampaign(
                campaign_id=campaign_id,
                provider="OPENAI_COMPATIBLE",
                cap_usd=Decimal("1"),
                reconciliation_status="READY",
            )
        )
        run = session.get(AgentRun, run_id)
        assert run is not None
        run.execution_managed = True
        run.status = "queued"
    claim = claim_next(AgentRun, run_id=run_id)
    assert claim is not None
    with SessionLocal.begin() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None
        run.execution_started = True
    return claim, budget, campaign_id


@pytest.mark.integration
def test_terminal_accounting_snapshot_does_not_hold_a_new_attempt(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim, budget, _ = _managed_budget_run(postgres_client, monkeypatch)
    run_id = claim.run_id
    kwargs = {
        "run_id": run_id,
        "settings": budget,
        "call_kind": "offline-recovery-test",
        "input_token_estimate": 12,
    }
    with bind_claim(claim):
        previous = reserve_model_call(**kwargs, operation_key="previous-operation")
    with SessionLocal.begin() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None
        run.status = "cancelled"
        run.lease_expires_at = None
    new_attempts = []

    @contextmanager
    def snapshot_then_start_next_attempt():
        with SessionLocal() as session:
            yield session
        settle_model_call(previous, (12, 8))
        with SessionLocal.begin() as session:
            run = session.get(AgentRun, run_id)
            assert run is not None
            run.status = "queued"
        next_claim = claim_next(AgentRun, run_id=run_id)
        assert next_claim is not None and next_claim.attempt == claim.attempt + 1
        with SessionLocal.begin() as session:
            run = session.get(AgentRun, run_id)
            assert run is not None
            run.execution_started = True
        with bind_claim(next_claim):
            new_attempts.append(reserve_model_call(**kwargs, operation_key="new-operation"))

    monkeypatch.setattr(worker_module, "SessionLocal", snapshot_then_start_next_attempt)
    _hold_unconfirmed_usage()
    (new_attempt,) = new_attempts
    with SessionLocal() as session:
        assert (
            session.scalar(select(ModelCallAttempt.status).where(ModelCallAttempt.id == previous))
            == "ESTIMATED"
        )
        assert (
            session.scalar(
                select(ModelCallAttempt.status).where(ModelCallAttempt.id == new_attempt)
            )
            == "RESERVED"
        )
    settle_model_call(new_attempt, (12, 8))


@pytest.mark.integration
def test_crash_preserves_provider_response_and_moves_exact_reservation_to_unknown(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim, budget, campaign_id = _managed_budget_run(postgres_client, monkeypatch)
    run_id = claim.run_id
    kwargs = {
        "run_id": run_id,
        "settings": budget,
        "call_kind": "offline-recovery-test",
        "input_token_estimate": 12,
    }
    with bind_claim(claim):
        attempt_id = reserve_model_call(**kwargs, operation_key="fixture-reserved-operation")
    _, evidence = record_model_response_evidence(
        attempt_id,
        {"visible": "offline response fixture"},
        provider_response_id="fixture-response-id",
    )
    with SessionLocal.begin() as session:
        attempt = session.get(ModelCallAttempt, attempt_id)
        assert attempt is not None
        reserved = attempt.reserved_cost_usd
        session.execute(
            text(
                "UPDATE agent_runs SET lease_expires_at = clock_timestamp() - interval '1 second' WHERE id=:id"
            ),
            {"id": run_id},
        )
    reconcile_expired(AgentRun)
    _hold_unconfirmed_usage()
    _hold_unconfirmed_usage()
    with bind_claim(claim), pytest.raises(ModelBudgetError, match="no longer owns"):
        reserve_model_call(**kwargs, operation_key="after-expiration")
    with SessionLocal() as session:
        attempt = session.get(ModelCallAttempt, attempt_id)
        assert attempt is not None and attempt.status == "UNKNOWN"
        assert attempt.provider_response_id == "fixture-response-id"
        assert attempt.response_evidence_sha256 == evidence and verify_model_response_evidence(
            attempt
        )
        campaign = session.get(ModelBudgetCampaign, (campaign_id, "OPENAI_COMPATIBLE"))
        assert (
            campaign is not None
            and campaign.reserved_cost_usd == 0
            and campaign.unknown_cost_usd == reserved
        )
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == campaign_id,
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        assert verify_usage_ledger_chain(events)
        (unknown,) = (event for event in events if event.event_type == "USAGE_UNKNOWN")
        assert unknown.reserved_delta_usd == -reserved and unknown.unknown_delta_usd == reserved


@pytest.mark.integration
def test_provider_timeout_retains_usage_and_does_not_retry_the_local_http_call(
    paused_dispatch: None,
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Event, Thread

    from langchain_core.messages import HumanMessage
    from pydantic import SecretStr

    from app.agent.provider import invoke_live_agent

    requests: list[str] = []
    unblock = Event()
    responded = Event()
    responses: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            requests.append(self.path)
            unblock.wait(timeout=10)
            receipt = {
                "id": "loopback-provider-response",
                "usage": {"input_tokens": 12, "output_tokens": 8},
            }
            responses.append(receipt)
            responded.set()
            content = json.dumps(receipt).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            try:
                self.wfile.write(content)
            except OSError:
                pass  # The HTTP client already timed out.

        def log_message(self, *_args) -> None:
            pass

    claim, budget, _ = _managed_budget_run(postgres_client, monkeypatch)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        local = budget.model_copy(
            update={
                "api_base": f"http://127.0.0.1:{server.server_port}/v1",
                "api_key": SecretStr("loopback-fixture-no-auth"),
                "timeout_seconds": 1,
                "model_name": "offline-budget-test-model",
            }
        )
        messages = [HumanMessage(content="Local test request")]
        try:
            with bind_claim(claim), pytest.raises(RuntimeError, match="cap is USD 0"):
                invoke_live_agent(
                    messages,
                    local.model_copy(update={"max_cost_usd": Decimal(0)}),
                    str(claim.run_id),
                    allow_tools=False,
                )
            assert not requests
            with bind_claim(claim), pytest.raises(RuntimeError, match="unknown"):
                invoke_live_agent(messages, local, str(claim.run_id), allow_tools=False)
            assert requests == ["/v1/chat/completions"]
            with bind_claim(claim), pytest.raises(ModelBudgetError):
                invoke_live_agent(messages, local, str(claim.run_id), allow_tools=False)
            assert requests == ["/v1/chat/completions"]
        finally:
            unblock.set()
            responded.wait(timeout=5)
            server.shutdown()
            thread.join(timeout=5)
    assert responded.is_set()
    with SessionLocal() as session:
        (attempt,) = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.run_id == claim.run_id)
        ).all()
        attempt_id = attempt.id
        assert attempt.status == "UNKNOWN" and attempt.reserved_cost_usd > 0
    assert mark_worker_exit(claim, "provider_timeout")
    settle_model_call(attempt_id, (12, 8))
    with SessionLocal() as session:
        row = session.get(ModelCallAttempt, attempt_id)
        assert row is not None and row.status == "UNKNOWN"

    (receipt,) = responses
    confirmed = receipt["usage"]["input_tokens"], receipt["usage"]["output_tokens"]
    _, evidence_hash = record_model_response_evidence(
        attempt_id,
        {
            "attempt_id": str(attempt_id),
            "provider_response_id": receipt["id"],
            **receipt["usage"],
        },
        provider_response_id=receipt["id"],
    )
    settle_model_call(attempt_id, (13, 8), response_evidence_sha256=evidence_hash)
    with SessionLocal() as session:
        assert session.get(ModelCallAttempt, attempt_id).status == "UNKNOWN"
    settle_model_call(attempt_id, confirmed, response_evidence_sha256=evidence_hash)
    settle_model_call(attempt_id, confirmed, response_evidence_sha256=evidence_hash)
    with SessionLocal() as session:
        row = session.get(ModelCallAttempt, attempt_id)
        assert row is not None and row.status == "ESTIMATED"
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.attempt_id == attempt_id,
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        assert verify_usage_ledger_chain(events)
        assert [event.event_type for event in events] == [
            "RESERVATION",
            "USAGE_UNKNOWN",
            "VERIFIED_LATE_SETTLEMENT",
        ]
        assert events[-1].unknown_delta_usd == -row.reserved_cost_usd

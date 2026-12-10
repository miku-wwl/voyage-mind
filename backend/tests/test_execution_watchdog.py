from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta
from threading import Event
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.base import empty_checkpoint
from psycopg.rows import dict_row
from sqlalchemy import select, text
from test_durable_crash import EVALUATION, TRIP, _wait

from app.agent.runtime import _checkpoint_dsn, initialize_checkpoint_store
from app.config.settings import settings
from app.evaluation.execution import _complete_evaluation
from app.execution import lifecycle
from app.execution import worker as worker_module
from app.execution.boundaries import operation_limit
from app.execution.checkpoints import FencedPostgresSaver, StaleCheckpointWrite
from app.execution.lifecycle import (
    ExecutionClaim,
    bind_claim,
    claim_next,
    lock_execution,
    mark_worker_exit,
    renew,
)
from app.execution.worker import ExecutionWorker, execute_claim
from app.main import app
from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, AgentRun, EvaluationRun, ModelCallAttempt, Trip


def test_mutation_api_rejects_oversized_fixed_and_chunked_requests() -> None:
    client = TestClient(app)
    try:
        path = "/api/trips"
        assert client.post(path, content=b"x" * 1_000_001).status_code == 413
        assert client.post(path, content=(b"x" * 600_000 for _ in range(2))).status_code == 413
    finally:
        client.close()


@pytest.fixture
def local_database() -> str:
    url = os.environ.get("VOYAGEMIND_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set VOYAGEMIND_TEST_DATABASE_URL to a disposable PostgreSQL database")
    assert url == settings.database_connection_url
    assert psycopg.conninfo.conninfo_to_dict(_checkpoint_dsn(url))["host"] in {"127.0.0.1", "localhost"}
    return url


@pytest.fixture
def submitting_client() -> Iterator[TestClient]:
    # HTTP routes share the real database. The test starts and stops its own supervisors.
    client = TestClient(app)
    yield client
    client.close()


def _queue(client: TestClient, goal: str) -> UUID:
    trip = client.post("/api/trips", json={**TRIP, "goal": goal}).json()
    response = client.post(f'/api/trips/{trip["id"]}/plan')
    assert response.status_code == 202, response.text
    return UUID(response.json()["id"])


def _blocked_probe(claim: ExecutionClaim) -> None:
    with SessionLocal.begin() as session:
        run = lock_execution(session, claim.model, claim.run_id)
        assert run is not None
        goal = None
        if isinstance(run, AgentRun):
            trip = session.get(Trip, run.trip_id)
            assert trip is not None
            goal = trip.request_json["goal"]
            if goal.startswith("Watchdog fixture: "):
                session.add(AgentEvent(
                    run_id=run.id, event_type="fixture.started", node="test",
                    message="Watchdog test entered the operation", data_json={"pid": os.getpid()},
                ))
        if isinstance(run, EvaluationRun) or (goal and goal.startswith("Watchdog fixture: ")):
            run.execution_started = True
    if isinstance(run, EvaluationRun):
        Event().wait()
    elif goal and goal.startswith("Watchdog fixture: "):
        kind = goal.removeprefix("Watchdog fixture: ")
        with operation_limit(kind, 3):
            Event().wait()
    else:
        execute_claim(claim)


@pytest.mark.integration
def test_hung_tool_and_solver_release_slots_and_evaluation_has_its_own_deadline(
    local_database: str, submitting_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Windows spawn may start several cold interpreters. The evaluator's whole-run
    # deadline is independent of subsequent operation deadlines in the planners.
    monkeypatch.setattr(settings, "evaluation_deadline_seconds", 55)
    # Make the whole-run limit the earliest bound in this test. Separate tests
    # exercise actual expired leases and failed renewals.
    monkeypatch.setattr(lifecycle, "LEASE_DURATION", timedelta(seconds=90))
    monkeypatch.setattr(worker_module, "LEASE_DURATION", timedelta(seconds=90))
    first = _queue(submitting_client, "Watchdog fixture: tool")
    second = _queue(submitting_client, "Watchdog fixture: solver")
    normal = _queue(submitting_client, TRIP["goal"])
    evaluation = submitting_client.post("/api/evaluations", json=EVALUATION)
    assert evaluation.status_code == 202
    evaluation_id = evaluation.json()["id"]
    worker = ExecutionWorker(_blocked_probe)
    worker.start()
    try:
        def planner_processes():
            return [slot.process for slot in worker._slots if slot.model is AgentRun and slot.process is not None]

        stalled = _wait(planner_processes, lambda entries: len(entries) == 2)

        def run(run_id: UUID):
            return submitting_client.get(f"/api/runs/{run_id}").json()

        first_row = _wait(lambda: run(first), lambda row: row["status"] == "failed", timeout=85)
        second_row = _wait(lambda: run(second), lambda row: row["status"] == "failed", timeout=85)
        assert first_row["recovery_status"] == second_row["recovery_status"] == "timed_out"
        assert first_row["execution_failure_kind"] == "tool_timeout"
        assert second_row["execution_failure_kind"] == "solver_timeout"
        result = _wait(lambda: run(normal), lambda row: row["status"] == "completed", timeout=85)
        assert result["execution_attempt"] == 1
        with SessionLocal() as session:
            pids = {
                event.data_json["pid"] for event in session.scalars(select(AgentEvent).where(
                    AgentEvent.run_id.in_([first, second]), AgentEvent.event_type == "fixture.started",
                ))
            }
            assert len(pids) == 2
            assert pids == {process.pid for process in stalled}
            assert all(process.poll() is not None for process in stalled)
            assert not session.scalars(select(ModelCallAttempt).where(
                ModelCallAttempt.run_id.in_([first, second, normal]),
            )).all()
        assert sum(slot.process is not None for slot in worker._slots) <= 3
        final = _wait(lambda: submitting_client.get(f"/api/evaluations/{evaluation_id}").json(),
                      lambda row: row["status"] == "failed", timeout=85)
        assert final["execution_failure_kind"] == "run_deadline"
        assert final["results"] == []
    finally:
        worker.close()
    assert all(slot.process is None for slot in worker._slots)


@pytest.mark.integration
def test_checkpoint_records_real_attempt_and_stale_write_cannot_change_checkpoint(
    local_database: str, submitting_client: TestClient,
) -> None:
    initialize_checkpoint_store(local_database)
    run_id = _queue(submitting_client, TRIP["goal"])
    first = claim_next(AgentRun, run_id=run_id)
    assert first is not None
    config = {"configurable": {"thread_id": str(run_id), "checkpoint_ns": ""}}
    with psycopg.connect(_checkpoint_dsn(local_database), autocommit=True, row_factory=dict_row) as connection:
        stale = FencedPostgresSaver(connection, first)
        first_checkpoint = stale.put(config, empty_checkpoint(), {}, {})
        stored = stale.get_tuple(first_checkpoint)
        assert stored and stored.metadata["voyagemind_execution_attempt"] == 1
        with SessionLocal.begin() as session:
            session.execute(text("""
                UPDATE agent_runs SET lease_expires_at = clock_timestamp() - interval '1 second' WHERE id = :id
            """), {"id": run_id})
        assert not renew(first)
        assert mark_worker_exit(first, "lease_expired")
        second = claim_next(AgentRun, run_id=run_id)
        assert second is not None and second.attempt == 2
        current = FencedPostgresSaver(connection, second)
        latest = current.put(first_checkpoint, empty_checkpoint(), {}, {})
        current.put_writes(latest, [("messages", "current attempt")], "task")
        row = current.get_tuple(latest)
        assert row and row.metadata["voyagemind_execution_attempt"] == 2
        with pytest.raises(StaleCheckpointWrite):
            stale.put(latest, empty_checkpoint(), {}, {})
        with pytest.raises(StaleCheckpointWrite):
            stale.put_writes(latest, [("messages", "stale attempt")], "task")
        with pytest.raises(StaleCheckpointWrite):
            current.put({"configurable": {"thread_id": "unrelated"}}, empty_checkpoint(), {}, {})
        after = current.get_tuple(latest)
        assert after and after.pending_writes == row.pending_writes
        assert mark_worker_exit(second, "shutdown")


@pytest.mark.integration
def test_evaluation_rolls_back_results_if_terminal_flush_crosses_deadline(
    local_database: str, submitting_client: TestClient,
) -> None:
    response = submitting_client.post("/api/evaluations", json=EVALUATION)
    assert response.status_code == 202
    evaluation = UUID(response.json()["id"])
    claim = claim_next(EvaluationRun, run_id=evaluation)
    assert claim is not None
    with psycopg.connect(_checkpoint_dsn(local_database), autocommit=True) as database:
        try:
            database.execute("""
                CREATE FUNCTION vm_evaluation_flush_gate() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN PERFORM pg_sleep(1.75); RETURN NEW; END $$;
                CREATE TRIGGER vm_evaluation_flush_gate BEFORE UPDATE ON evaluation_runs
                FOR EACH ROW WHEN (NEW.status = 'completed')
                EXECUTE FUNCTION vm_evaluation_flush_gate()
            """)
            with SessionLocal.begin() as session:
                session.execute(text("""
                    UPDATE evaluation_runs SET execution_started = TRUE,
                      execution_deadline_at = clock_timestamp() + interval '1 second' WHERE id = :id
                """), {"id": evaluation})
            with bind_claim(claim):
                _complete_evaluation(evaluation, rows=[{
                    "scenario_id": "flush-after-deadline", "success": True, "metrics": {},
                    "failure_details": [], "latency_ms": 1,
                }], summary={"cases": 1})
            assert mark_worker_exit(claim, "run_deadline")
        finally:
            database.execute("""
                DROP TRIGGER IF EXISTS vm_evaluation_flush_gate ON evaluation_runs;
                DROP FUNCTION IF EXISTS vm_evaluation_flush_gate()
            """)
    result = submitting_client.get(f"/api/evaluations/{evaluation}").json()
    assert result["status"] == "failed" and result["recovery_status"] == "timed_out"
    assert result["results"] == [] and result["summary"] is None

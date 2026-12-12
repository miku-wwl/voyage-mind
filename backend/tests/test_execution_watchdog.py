from __future__ import annotations

import csv
import io
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.base import empty_checkpoint
from psycopg.rows import dict_row
from sqlalchemy import event, select, text
from sqlalchemy.exc import DBAPIError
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
from app.persistence.db import SessionLocal, engine
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    EvaluationResult,
    EvaluationRun,
    ModelCallAttempt,
    Trip,
)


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


@pytest.mark.integration
@pytest.mark.parametrize("suffix", ["", "/export.json", "/export.csv"])
def test_evaluation_read_apis_do_not_wait_on_writer_row_lock(
    local_database: str, suffix: str,
) -> None:
    evaluation_id = uuid4()
    with SessionLocal.begin() as session:
        session.add(EvaluationRun(
            id=evaluation_id,
            dataset_version="planning-research-v1",
            strategy="DETERMINISTIC_OR_TOOLS_BASELINE",
            manifest_json={"snapshot_marker": "before"},
            status="running",
            summary_json={"snapshot_marker": "before", "dataset_sha256": "before-hash"},
            execution_managed=False,
        ))
        session.flush()
        session.add_all([
            EvaluationResult(
                evaluation_run_id=evaluation_id,
                scenario_id=scenario_id,
                success=True,
                metrics_json={"snapshot_marker": "before"},
                failure_details=[],
                latency_ms=14,
            )
            for scenario_id in ("b-before", "d-before")
        ])

    path = f"/api/evaluations/{evaluation_id}{suffix}"
    client = TestClient(app, raise_server_exceptions=False)
    try:
        with psycopg.connect(
            _checkpoint_dsn(local_database),
            autocommit=False,
            row_factory=dict_row,
            application_name="voyagemind-v223-lock-blocker",
        ) as writer, psycopg.connect(
            _checkpoint_dsn(local_database),
            autocommit=True,
            row_factory=dict_row,
            application_name="voyagemind-v223-lock-observer",
        ) as observer, ThreadPoolExecutor(max_workers=1) as executor:
            blocker_pid = writer.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
            writer.execute(
                "SELECT id FROM evaluation_runs WHERE id = %s FOR UPDATE",
                (evaluation_id,),
            ).fetchone()
            writer.execute(
                """
                UPDATE evaluation_runs
                SET status = 'completed',
                    manifest_json = %s::jsonb,
                    summary_json = %s::jsonb,
                    finished_at = clock_timestamp()
                WHERE id = %s
                """,
                (
                    '{"snapshot_marker":"after"}',
                    '{"snapshot_marker":"after","dataset_sha256":"after-hash"}',
                    evaluation_id,
                ),
            )
            writer.execute(
                """
                INSERT INTO evaluation_results
                    (id, evaluation_run_id, scenario_id, success, metrics_json, failure_details, latency_ms)
                VALUES (%s, %s, 'a-after', TRUE, '{"snapshot_marker":"after"}'::jsonb, '[]'::jsonb, 28)
                """,
                (uuid4(), evaluation_id),
            )

            started = time.perf_counter()
            response_future = executor.submit(client.get, path)
            waiting_activity = None
            wait_deadline = time.monotonic() + 1.5
            while time.monotonic() < wait_deadline and not response_future.done():
                waiting_activity = observer.execute(
                    """
                    SELECT pid, state, wait_event_type, wait_event, query,
                           pg_blocking_pids(pid) AS blocking_pids,
                           clock_timestamp() - xact_start AS transaction_age,
                           clock_timestamp() - query_start AS query_age
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND pid <> pg_backend_pid()
                      AND pid <> %s
                      AND state = 'active'
                      AND wait_event_type = 'Lock'
                      AND query ILIKE '%%evaluation_runs%%'
                    ORDER BY query_start DESC
                    LIMIT 1
                    """,
                    (blocker_pid,),
                ).fetchone()
                if waiting_activity is not None:
                    break
                time.sleep(0.01)

            lock_rows = []
            if waiting_activity is not None:
                waiter_pid = waiting_activity["pid"]
                lock_rows = observer.execute(
                    """
                    SELECT pid, locktype, mode, granted,
                           COALESCE(relation::regclass::text, '') AS relation,
                           transactionid::text AS transaction_id
                    FROM pg_locks
                    WHERE pid = ANY(%s)
                    ORDER BY pid, granted, locktype, mode
                    """,
                    ([blocker_pid, waiter_pid],),
                ).fetchall()

            response = response_future.result(timeout=4.0)
            elapsed = time.perf_counter() - started
            sqlstate = None
            if response.status_code != 200 and suffix == "":
                try:
                    with SessionLocal() as probe:
                        probe.scalar(
                            select(EvaluationRun)
                            .where(EvaluationRun.id == evaluation_id)
                            .with_for_update(read=True)
                        )
                except DBAPIError as exc:
                    sqlstate = getattr(exc.orig, "sqlstate", None)

            diagnostic = {
                "http_status": response.status_code,
                "elapsed_seconds": round(elapsed, 3),
                "blocker_pid": blocker_pid,
                "waiting_activity": waiting_activity,
                "locks": lock_rows,
                "direct_read_sqlstate": sqlstate,
            }
            assert response.status_code == 200, diagnostic
            assert elapsed < 2.0, diagnostic
            assert waiting_activity is None, diagnostic

            if suffix == "/export.csv":
                import csv
                import io

                rows = list(csv.DictReader(io.StringIO(response.text)))
                assert [row["scenario_id"] for row in rows] == ["b-before", "d-before"]
            else:
                payload = response.json()
                assert payload["status"] == "running"
                assert payload["manifest"]["snapshot_marker"] == "before"
                assert payload["summary"]["snapshot_marker"] == "before"
                assert [row["scenario_id"] for row in payload["results"]] == ["b-before", "d-before"]

            writer.commit()

        post_commit = client.get(f"/api/evaluations/{evaluation_id}{suffix}")
        assert post_commit.status_code == 200, post_commit.text
        if suffix == "/export.csv":
            import csv
            import io

            rows = list(csv.DictReader(io.StringIO(post_commit.text)))
            assert [row["scenario_id"] for row in rows] == ["a-after", "b-before", "d-before"]
        else:
            payload = post_commit.json()
            assert payload["status"] == "completed"
            assert payload["manifest"]["snapshot_marker"] == "after"
            assert payload["summary"]["snapshot_marker"] == "after"
            assert [row["scenario_id"] for row in payload["results"]] == [
                "a-after", "b-before", "d-before",
            ]
    finally:
        client.close()
        with SessionLocal.begin() as session:
            evaluation = session.get(EvaluationRun, evaluation_id)
            if evaluation is not None:
                session.delete(evaluation)


@pytest.mark.integration
@pytest.mark.parametrize("suffix", ["", "/export.json", "/export.csv"])
def test_evaluation_read_apis_keep_snapshot_when_writer_commits_after_select(
    local_database: str, suffix: str,
) -> None:
    evaluation_id = uuid4()
    with SessionLocal.begin() as session:
        session.add(EvaluationRun(
            id=evaluation_id,
            dataset_version="planning-research-v1",
            strategy="DETERMINISTIC_OR_TOOLS_BASELINE",
            manifest_json={"snapshot_marker": "before"},
            status="running",
            summary_json={"snapshot_marker": "before", "dataset_sha256": "before-hash"},
            execution_managed=False,
        ))
        session.flush()
        session.add_all([
            EvaluationResult(
                evaluation_run_id=evaluation_id,
                scenario_id=scenario_id,
                success=True,
                metrics_json={"snapshot_marker": "before"},
                failure_details=[],
                latency_ms=14,
            )
            for scenario_id in ("b-before", "d-before")
        ])

    statement_started = Event()
    release_reader = Event()
    read_statement_count = 0

    def pause_after_snapshot(
        connection, cursor, statement, parameters, context, executemany,
    ) -> None:
        nonlocal read_statement_count
        lowered = statement.lower()
        if "select" in lowered and "evaluation_runs" in lowered and "evaluation_results" in lowered:
            read_statement_count += 1
            if not statement_started.is_set():
                statement_started.set()
                if not release_reader.wait(timeout=10):
                    raise TimeoutError("reader was not released after the concurrent commit")

    path = f"/api/evaluations/{evaluation_id}{suffix}"
    client = TestClient(app, raise_server_exceptions=False)
    event.listen(engine, "after_cursor_execute", pause_after_snapshot)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            response_future = executor.submit(client.get, path)
            assert statement_started.wait(timeout=5), "API did not execute its evaluation snapshot query"
            with psycopg.connect(
                _checkpoint_dsn(local_database),
                autocommit=False,
                application_name="voyagemind-v223-snapshot-commit",
            ) as writer:
                writer.execute(
                    """
                    UPDATE evaluation_runs
                    SET status = 'completed', manifest_json = %s::jsonb,
                        summary_json = %s::jsonb, finished_at = clock_timestamp()
                    WHERE id = %s
                    """,
                    (
                        '{"snapshot_marker":"after"}',
                        '{"snapshot_marker":"after","dataset_sha256":"after-hash"}',
                        evaluation_id,
                    ),
                )
                writer.execute(
                    """
                    INSERT INTO evaluation_results
                        (id, evaluation_run_id, scenario_id, success, metrics_json,
                         failure_details, latency_ms)
                    VALUES (%s, %s, 'a-after', TRUE,
                            '{"snapshot_marker":"after"}'::jsonb, '[]'::jsonb, 28)
                    """,
                    (uuid4(), evaluation_id),
                )
                writer.commit()

            release_reader.set()
            response = response_future.result(timeout=10)
            assert response.status_code == 200, response.text
            assert read_statement_count == 1
            if suffix == "/export.csv":
                rows = list(csv.DictReader(io.StringIO(response.text)))
                assert rows[0]["dataset_sha256"] == "before-hash"
                assert [row["scenario_id"] for row in rows] == ["b-before", "d-before"]
            else:
                payload = response.json()
                assert payload["status"] == "running"
                assert payload["manifest"]["snapshot_marker"] == "before"
                assert payload["summary"]["dataset_sha256"] == "before-hash"
                assert [row["scenario_id"] for row in payload["results"]] == [
                    "b-before", "d-before",
                ]

        after_commit = client.get(path)
        assert after_commit.status_code == 200, after_commit.text
        if suffix == "/export.csv":
            rows = list(csv.DictReader(io.StringIO(after_commit.text)))
            assert rows[0]["dataset_sha256"] == "after-hash"
            assert [row["scenario_id"] for row in rows] == [
                "a-after", "b-before", "d-before",
            ]
        else:
            payload = after_commit.json()
            assert payload["status"] == "completed"
            assert payload["manifest"]["snapshot_marker"] == "after"
            assert payload["summary"]["dataset_sha256"] == "after-hash"
            assert [row["scenario_id"] for row in payload["results"]] == [
                "a-after", "b-before", "d-before",
            ]
    finally:
        release_reader.set()
        event.remove(engine, "after_cursor_execute", pause_after_snapshot)
        client.close()
        with SessionLocal.begin() as session:
            evaluation = session.get(EvaluationRun, evaluation_id)
            if evaluation is not None:
                session.delete(evaluation)


@pytest.mark.integration
def test_evaluation_read_api_compatibility_and_empty_results(local_database: str) -> None:
    statuses = ("queued", "running", "completed", "cancelled", "failed")
    evaluations = {
        status: uuid4()
        for status in statuses
    }
    with SessionLocal.begin() as session:
        session.add_all([
            EvaluationRun(
                id=evaluation_id,
                dataset_version="planning-research-v1",
                strategy="DETERMINISTIC_OR_TOOLS_BASELINE",
                manifest_json={"status": status},
                status=status,
                summary_json={"status": status} if status == "completed" else None,
                failure_reason="fixture failure" if status == "failed" else None,
                finished_at=None if status in {"queued", "running"} else datetime.now(timezone.utc),
                execution_managed=False,
            )
            for status, evaluation_id in evaluations.items()
        ])
        session.flush()
        session.add_all([
            EvaluationResult(
                evaluation_run_id=evaluations["completed"],
                scenario_id=scenario_id,
                success=scenario_id == "a-scenario",
                metrics_json={"failure_category": "fixture"} if scenario_id == "z-scenario" else {},
                failure_details=["fixture detail"] if scenario_id == "z-scenario" else [],
                latency_ms=28 if scenario_id == "z-scenario" else 14,
            )
            for scenario_id in ("z-scenario", "a-scenario")
        ])

    client = TestClient(app)
    response_fields = {
        "id", "dataset_version", "strategy", "status", "execution_attempt",
        "recovery_status", "execution_failure_kind", "execution_queued_at",
        "execution_claimed_at", "execution_deadline_at", "cancel_requested",
        "manifest", "summary", "failure_reason", "started_at", "finished_at", "results",
    }
    csv_fields = [
        "run_id", "dataset_version", "dataset_sha256", "source_git_sha", "strategy",
        "scenario_id", "success", "latency_ms", "failure_category", "metrics_json",
        "failure_details_json",
    ]
    try:
        for status, evaluation_id in evaluations.items():
            response = client.get(f"/api/evaluations/{evaluation_id}")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert set(payload) == response_fields
            assert payload["status"] == status
            if status == "completed":
                assert [row["scenario_id"] for row in payload["results"]] == [
                    "a-scenario", "z-scenario",
                ]
            else:
                assert payload["results"] == []

        completed_id = evaluations["completed"]
        detail = client.get(f"/api/evaluations/{completed_id}")
        exported_json = client.get(f"/api/evaluations/{completed_id}/export.json")
        assert exported_json.status_code == 200
        assert exported_json.json() == detail.json()
        assert [row["scenario_id"] for row in detail.json()["results"]] == [
            "a-scenario", "z-scenario",
        ]
        assert all(set(row) == {
            "id", "scenario_id", "success", "metrics", "failure_details", "latency_ms",
        } for row in detail.json()["results"])

        exported_csv = client.get(f"/api/evaluations/{completed_id}/export.csv")
        assert exported_csv.status_code == 200
        parsed_csv = list(csv.reader(io.StringIO(exported_csv.text)))
        assert parsed_csv[0] == csv_fields
        assert [row[5] for row in parsed_csv[1:]] == ["a-scenario", "z-scenario"]
        assert parsed_csv[1][2] == ""
        assert parsed_csv[2][8] == "fixture"

        missing_id = uuid4()
        for suffix in ("", "/export.json", "/export.csv"):
            missing = client.get(f"/api/evaluations/{missing_id}{suffix}")
            assert missing.status_code == 404
    finally:
        client.close()
        with SessionLocal.begin() as session:
            for evaluation_id in evaluations.values():
                evaluation = session.get(EvaluationRun, evaluation_id)
                if evaluation is not None:
                    session.delete(evaluation)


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


def test_lease_watchdog_uses_per_claim_heartbeat_time_after_serial_dispatch_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Clock:
        now = 100.0

        def monotonic(self) -> float:
            return self.now

    class RunningProcess:
        def __init__(self) -> None:
            self.alive = True
            self.stdin = None
            self.stdout = None

        def poll(self) -> int | None:
            return None if self.alive else 0

        def kill(self) -> None:
            self.alive = False

        def wait(self, timeout: float | None = None) -> int:
            self.alive = False
            return 0

    clock = Clock()
    monkeypatch.setattr(worker_module, "time", SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(worker_module, "dispatch_wakeup", Event())
    monkeypatch.setattr(worker_module, "notify_events", lambda: None)
    worker = ExecutionWorker(lambda _claim: None)
    worker.checkpoint_ready = True
    worker._stop.set()
    worker._drain_until = clock.now

    slot = worker._slots[-1]
    claim = ExecutionClaim(EvaluationRun, uuid4(), attempt=1, deadline_seconds=240)
    slot.claim = claim
    slot.claimed_at = clock.now
    slot.deadline = clock.now + claim.deadline_seconds
    slot.lease_limit = clock.now + worker_module.LEASE_DURATION.total_seconds()
    slot.process = RunningProcess()  # type: ignore[assignment]

    def preceding_serial_database_operation() -> None:
        # A preceding slot's dispatcher work consumes time before this claim's
        # renewal. The database still accepts the renewal and starts a fresh lease.
        clock.now += 20

    worker._slots[0].finish = preceding_serial_database_operation  # type: ignore[method-assign]
    database_lease_expiry: list[float] = []

    def renew_at_database_time(_claim: ExecutionClaim) -> bool:
        database_lease_expiry.append(clock.now + worker_module.LEASE_DURATION.total_seconds())
        return True

    monkeypatch.setattr(worker_module, "renew", renew_at_database_time)
    monkeypatch.setattr(worker_module, "cancellation_requested", lambda _claim: False)
    monkeypatch.setattr(worker_module, "reconcile_expired", lambda _model: None)
    monkeypatch.setattr(worker_module, "_hold_unconfirmed_usage", lambda: setattr(clock, "now", clock.now + 11))

    worker._loop()
    assert database_lease_expiry == [150.0]
    assert database_lease_expiry[0] > clock.now

    # A fresh DB lease must not be reaped by a timestamp captured before serial
    # dispatcher work. The old loop-start timestamp incorrectly expires at 130.
    slot.observe(clock.now, drain_expired=False)
    assert slot.exit_reason is None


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

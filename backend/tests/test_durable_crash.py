from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import func, select

from app.agent.runtime import _checkpoint_dsn, initialize_checkpoint_store
from app.config.settings import settings
from app.execution.worker import ExecutionWorker
from app.main import app
from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, ModelCallAttempt

T = TypeVar("T")
TRIP = {
    "goal": "Auckland to Rotorua in three days",
    "origin": "Auckland",
    "destination": "Rotorua",
    "start_date": "2027-01-10",
    "end_date": "2027-01-12",
    "currency": "NZD",
    "budget_total_minor": 300_000,
    "transportation": "driving",
    "max_daily_driving_minutes": 240,
    "must_visit": ["Rotorua"],
}
EVALUATION = {"dataset_version": "nz-reference-v1", "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE"}


def _wait(check: Callable[[], T], ready: Callable[[T], bool], *, timeout: float = 60) -> T:
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        value = check()
        if ready(value):
            return value
        time.sleep(0.1)
    pytest.fail(f"Isolated PostgreSQL execution did not reach the expected state. Last observation: {value}")


@contextmanager
def _server(dsn: str, log_path: Path) -> Iterator[tuple[subprocess.Popen, httpx.Client]]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {key: value for key, value in os.environ.items() if not key.startswith(("VOYAGEMIND_", "AWS_", "DEEPSEEK_"))}
    env.update({
        "VOYAGEMIND_DATABASE_URL": dsn,
        "VOYAGEMIND_MODEL_PROVIDER": "FIXTURE_MODEL",
        "VOYAGEMIND_MODEL_NAME": "fixture-nz-travel-v1",
        "VOYAGEMIND_MAX_COST_USD": "0",
        "VOYAGEMIND_MAX_BATCH_COST_USD": "0",
        "AWS_EC2_METADATA_DISABLED": "true",
    })
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=Path(__file__).resolve().parents[1], env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api", timeout=4.0, trust_env=False) as client:
                def healthy() -> bool:
                    if process.poll() is not None:
                        pytest.fail(f"Isolated Uvicorn exited ({process.returncode}); see {log_path}")
                    try:
                        return client.get("/health").json() == {"status": "healthy", "database": "postgresql"}
                    except httpx.TransportError:
                        return False

                _wait(healthy, bool, timeout=35)
                yield process, client
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=8)


def _queue_trip(client: TestClient) -> tuple[UUID, UUID]:
    trip = client.post("/api/trips", json=TRIP)
    assert trip.status_code == 201
    trip_id = UUID(trip.json()["id"])
    plan = client.post(f"/api/trips/{trip_id}/plan")
    assert plan.status_code == 202
    assert plan.json()["status"] == "queued"
    return trip_id, UUID(plan.json()["id"])


def _add_terminal_gate(
    connection: psycopg.Connection, table: str, trigger: str, run_id: UUID, lock_key: int,
) -> None:
    connection.execute(sql.SQL("""
        CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock({key});
            RETURN NEW;
        END
        $$;
        CREATE TRIGGER {name} BEFORE UPDATE ON {table}
        FOR EACH ROW WHEN (NEW.id = {run_id} AND NEW.status IN ('completed', 'awaiting_clarification', 'failed'))
        EXECUTE FUNCTION {name}();
    """).format(
        name=sql.Identifier(trigger), table=sql.Identifier(table),
        key=sql.Literal(lock_key), run_id=sql.Literal(run_id),
    ))


@pytest.mark.integration
def test_killed_api_reconciles_queued_claimed_and_inflight_product_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    test_url = os.environ.get("VOYAGEMIND_TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set VOYAGEMIND_TEST_DATABASE_URL for isolated process recovery")
    assert settings.database_connection_url == test_url
    dsn = _checkpoint_dsn(test_url)
    assert psycopg.conninfo.conninfo_to_dict(dsn).get("host") in {"127.0.0.1", "localhost"}
    monkeypatch.setattr(ExecutionWorker, "start", lambda _self: None)
    initialize_checkpoint_store(test_url)

    with TestClient(app) as local:
        first_trip, first = _queue_trip(local)
        second_trip, second = _queue_trip(local)
        _, third = _queue_trip(local)
        queued_eval = local.post("/api/evaluations", json=EVALUATION)
        assert queued_eval.status_code == 202
        evaluation = UUID(queued_eval.json()["id"])
        assert local.post("/api/evaluations", json=EVALUATION).json()["id"] == str(evaluation)
    # Both terminal writes wait on test-owned PostgreSQL locks. The second
    # planner has a committed claim and waits on its trip before marking start.
    gates = [("agent_runs", first, 45429501), ("evaluation_runs", evaluation, 45429502)]
    names = []
    with psycopg.connect(dsn, autocommit=True) as controller:
        try:
            for table, run_id, key in gates:
                identifier = "vm_crash_" + uuid4().hex
                _add_terminal_gate(controller, table, identifier, run_id, key)
                names.append((table, identifier))
                controller.execute("SELECT pg_advisory_lock(%s)", (key,))
            with psycopg.connect(dsn) as trip_lock:
                trip_lock.execute("SELECT id FROM trips WHERE id = %s FOR UPDATE", (second_trip,))
                with _server(test_url, tmp_path / "before-crash.log") as (process, client):
                    def terminal_gates():
                        locks = controller.execute("""
                            SELECT objid FROM pg_locks
                            WHERE locktype='advisory' AND objid IN (45429501,45429502) AND NOT granted
                        """).fetchall()
                        states = controller.execute(
                            "SELECT status, execution_started, execution_attempt FROM agent_runs WHERE id IN (%s,%s,%s) ORDER BY created_at",
                            (first, second, third),
                        ).fetchall()
                        return locks, states

                    _wait(terminal_gates, lambda snapshot: len(snapshot[0]) == 2, timeout=18)
                    assert client.get(f"/runs/{first}").json()["execution_started"] is True
                    assert client.get(f"/runs/{second}").json()["status"] == "running"
                    assert client.get(f"/runs/{second}").json()["execution_started"] is False
                    assert client.get(f"/runs/{third}").json()["execution_attempt"] == 0
                    assert client.get(f"/runs/{third}").json()["status"] == "queued"
                    assert controller.execute(
                        "SELECT status FROM evaluation_runs WHERE id = %s", (evaluation,)
                    ).fetchone()[0] == "running"
                    process.kill()
                    process.wait(timeout=15)
                    assert process.returncode != 0
        finally:
            controller.execute("SELECT pg_advisory_unlock_all()")
            for table, identifier in names:
                controller.execute(sql.SQL("DROP TRIGGER {} ON {}; DROP FUNCTION {}()").format(
                    sql.Identifier(identifier), sql.Identifier(table), sql.Identifier(identifier),
                ))

    with _server(test_url, tmp_path / "after-crash.log") as (_process, client):
        def get_run(run_id):
            return client.get(f"/runs/{run_id}").json()
        completed = _wait(lambda: get_run(third), lambda row: row["status"] == "completed")
        assert completed["execution_attempt"] == 1
        # The actual persisted leases expire. The test does not edit timestamps.
        recovered = _wait(lambda: get_run(second), lambda row: row["status"] == "completed")
        assert recovered["execution_attempt"] == 2
        assert recovered["recovery_status"] == "requeued"
        lost = get_run(first)
        assert lost["status"] == "failed" and lost["recovery_status"] == "interrupted"
        assert lost["execution_attempt"] == 1 and lost["finished_at"]
        assert client.get(f"/trips/{first_trip}").json()["itinerary"] is None
        interrupted_eval = client.get(f"/evaluations/{evaluation}").json()
        assert interrupted_eval["status"] == "failed"
        assert interrupted_eval["recovery_status"] == "interrupted"
        assert interrupted_eval["results"] == []
        assert client.get(f"/evaluations/{evaluation}/export.json").json()["results"] == []
        retry = client.post(f"/trips/{first_trip}/plan").json()["id"]
        assert retry != str(first)
        _wait(lambda: get_run(retry), lambda row: row["status"] == "completed")
        assert get_run(first)["recovery_status"] == "interrupted"

    with SessionLocal() as session:
        terminal_count = session.scalar(select(func.count()).select_from(AgentEvent).where(
            AgentEvent.run_id == first, AgentEvent.node == "recovery", AgentEvent.event_type == "run.failed",
        ))
        assert terminal_count == 1
        assert session.scalar(select(func.count()).select_from(ModelCallAttempt).where(
            ModelCallAttempt.run_id.in_([first, second, third, UUID(retry)]),
        )) == 0

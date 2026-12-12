from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from typing import TextIO

from sqlalchemy import select

from app.agent.budget import mark_model_call_unknown
from app.agent.runtime import initialize_checkpoint_store
from app.config.settings import settings
from app.evaluation.execution import run_evaluation_task
from app.execution.boundaries import ControlMessage
from app.execution.lifecycle import (
    LEASE_DURATION,
    ExecutionClaim,
    RunModel,
    bind_claim,
    cancellation_requested,
    claim_next,
    mark_worker_exit,
    reconcile_expired,
    renew,
)
from app.execution.planning import run_agent_task
from app.execution.signals import dispatch_wakeup, notify_events
from app.persistence.db import SessionLocal
from app.persistence.models import AgentRun, EvaluationRun, ModelCallAttempt

log = logging.getLogger(__name__)
IDLE_POLL_SECONDS = 0.5
ACTIVE_POLL_SECONDS = 0.05
HEARTBEAT_SECONDS = 4.0
PROCESS_STOP_SECONDS = 0.5


def execution_python(env: dict[str, str]) -> str:
    """Return the interpreter whose OS process will do the work."""
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        # The Windows venv python.exe is a redirector with its own PID.
        # Launch the base binary directly while retaining the venv's sys.prefix.
        env["__PYVENV_LAUNCHER__"] = sys.executable
        return getattr(sys, "_base_executable", sys.executable)
    return sys.executable


def execute_claim(claim: ExecutionClaim) -> None:
    with bind_claim(claim):
        if claim.model is AgentRun:
            run_agent_task(str(claim.run_id), str(claim.trip_id))
        else:
            run_evaluation_task(str(claim.run_id))


def _read_child(stream: TextIO, outbox: Queue[ControlMessage], stop: Event) -> None:
    try:
        for frame in stream:
            status, sequence, kind, stamp = json.loads(frame)
            while not stop.is_set():
                try:
                    outbox.put((status, sequence, kind, stamp), timeout=0.1)
                    break
                except Full:
                    continue
    except (OSError, ValueError):
        return


class ExecutionSlot:
    """At most one process and one durable claim, including during reclamation."""

    def __init__(self, model: RunModel, execute: Callable[[ExecutionClaim], None]) -> None:
        self.model = model
        self.lock = Lock()
        self._execute = execute
        self.process: subprocess.Popen[str] | None = None
        self._reader: Thread | None = None
        self._reader_stop = Event()
        self._messages: Queue[ControlMessage] = Queue(maxsize=256)
        self.claim: ExecutionClaim | None = None
        self.deadline = 0.0
        self.claimed_at = 0.0
        self.lease_limit = 0.0
        self.cancel_limit: float | None = None
        self.exit_reason: str | None = None
        self.operations: dict[int, tuple[str, float]] = {}
        self.stale_writes_rejected = 0

    def submit(self, claim: ExecutionClaim, claimed_at: float) -> None:
        self.claim = claim
        self.claimed_at = claimed_at
        self.deadline = claimed_at + (claim.deadline_seconds or settings.planning_deadline_seconds)
        self.lease_limit = claimed_at + LEASE_DURATION.total_seconds()
        self.cancel_limit = None
        self.exit_reason = None
        self.operations.clear()
        if self.process is None:
            env = dict(os.environ)
            command = [execution_python(env), "-u", "-m", "app.execution.process"]
            if self._execute is not execute_claim:
                # Integration fixtures inject an importable callable, never a
                # function name from an HTTP request or a persisted run.
                module = self._execute.__module__
                source = sys.modules[module].__file__
                assert source is not None
                command.append(f"{module}:{self._execute.__name__}")
                env["PYTHONPATH"] = os.pathsep.join([
                    str(Path(source).resolve().parent), env.get("PYTHONPATH", ""),
                ])
            self.process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                encoding="utf-8", bufsize=1, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert self.process.stdout is not None
            self._reader_stop = Event()
            self._messages = Queue(maxsize=256)
            self._reader = Thread(
                target=_read_child, args=(self.process.stdout, self._messages, self._reader_stop),
                name="voyagemind-worker-output", daemon=True,
            )
            self._reader.start()
        assert self.process.stdin is not None
        print(json.dumps({
            "type": "planning" if claim.model is AgentRun else "evaluation",
            "run_id": str(claim.run_id),
            "attempt": claim.attempt,
            "trip_id": str(claim.trip_id) if claim.trip_id is not None else None,
            "deadline_seconds": claim.deadline_seconds,
        }), file=self.process.stdin, flush=True)

    def _receive(self) -> None:
        try:
            for _ in range(128):
                status, number, kind, deadline = self._messages.get_nowait()
                if status == "begin":
                    self.operations[number] = (kind, deadline)
                elif status == "end":
                    op = self.operations.pop(number, None)
                    if op and deadline >= op[1]:
                        self.exit_reason = f"{op[0]}_timeout"
                elif status == "stale_write":
                    self.stale_writes_rejected += 1
                else:
                    if self.operations:
                        self.exit_reason = self.exit_reason or "unfinished_operation"
                    self.operations.clear()
                    reason = {"done": "completed", "timeout": f"{kind}_timeout"}.get(status, "worker_exit")
                    self.exit_reason = self.exit_reason or reason
                    dispatch_wakeup.set()
                    notify_events()
        except Empty:
            return

    def observe(self, now: float, drain_expired: bool) -> None:
        self._receive()
        alive = self.process is not None and self.process.poll() is None
        if self.process is not None and not alive:
            self.stop_process()
            self._receive()
        if self.claim is None:
            return
        if self.exit_reason is None:
            expired = [(deadline, kind) for kind, deadline in self.operations.values() if now >= deadline]
            if expired:
                self.exit_reason = f"{min(expired)[1]}_timeout"
            elif now >= self.deadline:
                self.exit_reason = "run_deadline"
            elif drain_expired:
                self.exit_reason = "shutdown"
            elif self.cancel_limit is not None and now >= self.cancel_limit:
                self.exit_reason = "forced_cancellation"
            elif now >= self.lease_limit:
                self.exit_reason = "lease_expired"
            elif not alive:
                self.exit_reason = "worker_exit"
        if self.exit_reason not in (None, "completed"):
            self.stop_process(force=True)

    def stop_process(self, *, force: bool = False, graceful: bool = False) -> None:
        process = self.process
        if process is None:
            return
        if process.poll() is None and graceful and process.stdin is not None:
            try:
                print("null", file=process.stdin, flush=True)
                process.wait(PROCESS_STOP_SECONDS)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None and force:
            process.kill()
            try:
                process.wait(PROCESS_STOP_SECONDS)
            except subprocess.TimeoutExpired:
                return
        if process.poll() is None:
            return
        if self._reader is not None:
            self._reader.join(PROCESS_STOP_SECONDS)
            self._reader_stop.set()
            self._reader.join(PROCESS_STOP_SECONDS)
        if process.stdin is not None:
            with suppress(OSError):
                process.stdin.close()
        if process.stdout is not None:
            process.stdout.close()
        self.process, self._reader = None, None

    def finish(self) -> None:
        with self.lock:
            claim, reason = self.claim, self.exit_reason
            if claim is None or reason is None or (reason != "completed" and self.process is not None):
                return
        if mark_worker_exit(claim, "worker_exit" if reason == "completed" else reason):
            with self.lock:
                self.claim, self.exit_reason = None, None
            notify_events()
            if reason != "completed":
                log.info(
                    "execution_reaped run_id=%s attempt=%d reason=%s elapsed_ms=%d",
                    claim.run_id, claim.attempt, reason, (time.monotonic() - self.claimed_at) * 1000,
                )


def _hold_unconfirmed_usage() -> None:
    # Snapshot the reservations belonging to terminal runs. A run can be
    # resumed after this read, so expanding a run ID later would touch new work.
    with SessionLocal() as session:
        attempts = session.scalars(
            select(ModelCallAttempt.id).join(AgentRun, AgentRun.id == ModelCallAttempt.run_id).where(
                AgentRun.execution_managed.is_(True), AgentRun.status.not_in(("queued", "running")),
                ModelCallAttempt.status == "RESERVED",
            ).order_by(ModelCallAttempt.created_at, ModelCallAttempt.id).limit(32)
        ).all()
    for attempt_id in attempts:
        try:
            mark_model_call_unknown(attempt_id, "ExecutionEndedWithoutConfirmedUsage")
        except Exception as exc:
            log.warning("Terminal attempt %s retains its budget hold (%s)", attempt_id, type(exc).__name__)


class ExecutionWorker:
    """Supervise two planner processes and one evaluator without a second queue."""

    def __init__(self, execute: Callable[[ExecutionClaim], None] = execute_claim) -> None:
        self._stop = Event()
        self._watch_stop = Event()
        self._worker = Thread(target=self._loop, name="voyagemind-dispatch", daemon=True)
        self._watchdog = Thread(target=self._watch, name="voyagemind-watchdog", daemon=True)
        self._slots = [ExecutionSlot(model, execute) for model in (AgentRun, AgentRun, EvaluationRun)]
        self.state = "starting"
        self.checkpoint_ready = False
        self._drain_until: float | None = None
        self._database_seen_at = 0.0

    def start(self) -> None:
        self._watchdog.start()
        self._worker.start()

    def close(self) -> None:
        self._drain_until = time.monotonic() + settings.worker_drain_seconds
        self._stop.set()
        dispatch_wakeup.set()
        if self._worker.is_alive():
            self._worker.join(timeout=settings.worker_drain_seconds + 4)
        if self._worker.is_alive():
            log.warning("Dispatcher did not reach PostgreSQL before the shutdown limit")
        self._watch_stop.set()
        if self._watchdog.is_alive():
            self._watchdog.join(timeout=4)

    def capacity(self) -> dict[str, object]:
        responsive = time.monotonic() - self._database_seen_at < 5
        state = "degraded" if self.state in {"ready", "running"} and not responsive else self.state
        return {
            "state": state,
            "database_responsive": responsive and state not in {"starting", "degraded", "stopped"},
            "checkpoint_ready": self.checkpoint_ready,
            "planning_slots": 2,
            "evaluation_slots": 1,
            "planning_active": sum(slot.claim is not None for slot in self._slots if slot.model is AgentRun),
            "evaluation_active": sum(slot.claim is not None for slot in self._slots if slot.model is EvaluationRun),
            "stale_writes_rejected": sum(slot.stale_writes_rejected for slot in self._slots),
        }

    def _watch(self) -> None:
        # Physical deadlines still run while the dispatcher's database socket is blocked.
        try:
            while not self._watch_stop.is_set():
                now = time.monotonic()
                draining = self._drain_until is not None and now >= self._drain_until
                for slot in self._slots:
                    with slot.lock:
                        slot.observe(now, draining)
                active = any(slot.claim is not None for slot in self._slots)
                self._watch_stop.wait(ACTIVE_POLL_SECONDS if active else 0.1)
        finally:
            self.state = "stopping"
            for slot in self._slots:
                with slot.lock:
                    slot.stop_process(force=True, graceful=slot.claim is None)
            self.state = "stopped"

    def _loop(self) -> None:
        next_heartbeat = 0.0
        next_poll = 0.0
        next_retry = 0.0
        next_warning = 0.0
        try:
            while True:
                now = time.monotonic()
                draining = self._stop.is_set()
                drain_expired = self._drain_until is not None and now >= self._drain_until
                active = any(slot.claim is not None for slot in self._slots)
                if draining:
                    self.state = "draining"
                    if not active:
                        break
                awakened = dispatch_wakeup.is_set()
                dispatch_wakeup.clear()
                if now >= next_retry:
                    try:
                        if not self.checkpoint_ready and not draining:
                            initialize_checkpoint_store(settings.database_connection_url)
                            self.checkpoint_ready = True
                        if self.checkpoint_ready:
                            for slot in self._slots:
                                slot.finish()
                            if now >= next_heartbeat:
                                for slot in self._slots:
                                    claim = slot.claim
                                    if claim is not None and slot.exit_reason is None:
                                        renewal_started = time.monotonic()
                                        renewed = renew(claim)
                                        cancelled = slot.cancel_limit is None and cancellation_requested(claim)
                                        with slot.lock:
                                            if renewed:
                                                slot.lease_limit = renewal_started + LEASE_DURATION.total_seconds()
                                            if cancelled:
                                                slot.cancel_limit = now + settings.cancellation_grace_seconds
                                for model in (AgentRun, EvaluationRun):
                                    reconcile_expired(model)
                                _hold_unconfirmed_usage()
                                next_heartbeat = now + HEARTBEAT_SECONDS
                                notify_events()
                            if not self._stop.is_set() and (awakened or now >= next_poll):
                                for slot in self._slots:
                                    if slot.claim is None and not self._stop.is_set():
                                        claim = claim_next(slot.model)
                                        if claim is not None:
                                            if self._stop.is_set():
                                                mark_worker_exit(claim, "shutdown")
                                                break
                                            with slot.lock:
                                                slot.submit(claim, time.monotonic())
                                next_poll = now + IDLE_POLL_SECONDS
                                self._database_seen_at = time.monotonic()
                        if not draining:
                            self.state = "running" if active else "ready"
                    except Exception as exc:
                        if not draining:
                            self.state = "degraded"
                        next_retry = time.monotonic() + 0.75
                        if now >= next_warning:
                            log.warning("execution_dispatch_degraded class=%s", type(exc).__name__)
                            next_warning = now + 15
                if drain_expired:
                    break
                delay = ACTIVE_POLL_SECONDS if any(s.claim is not None for s in self._slots) else IDLE_POLL_SECONDS
                dispatch_wakeup.wait(delay)
        finally:
            self._watch_stop.set()

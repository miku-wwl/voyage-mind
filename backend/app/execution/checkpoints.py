from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from threading import RLock
from typing import Any

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.postgres import PostgresSaver

from app.execution.boundaries import stale_write_reporter
from app.execution.lifecycle import ExecutionClaim, current_claim
from app.persistence.models import AgentRun


class StaleCheckpointWrite(RuntimeError):
    """The writer no longer owns the product run that uses this thread."""


class FencedPostgresSaver(PostgresSaver):
    """Use the same connection and transaction for checkpoint writes and their fence."""

    def __init__(self, connection: psycopg.Connection[dict[str, Any]], claim: ExecutionClaim) -> None:
        super().__init__(connection)
        self._connection = connection
        self._claim = claim
        self._rejected = stale_write_reporter()
        # The upstream cursor serializes shared-connection access with this lock.
        # Reentrancy keeps that serialization across the encompassing transaction.
        self.lock = RLock()  # type: ignore[assignment]

    def _guard(self) -> None:
        allowed = self._connection.execute(
            """
            SELECT id FROM agent_runs
            WHERE id = %s AND execution_managed AND status = 'running'
              AND execution_attempt = %s AND lease_expires_at > clock_timestamp()
              AND (execution_deadline_at IS NULL OR execution_deadline_at > clock_timestamp())
            FOR UPDATE
            """,
            (self._claim.run_id, self._claim.attempt),
        ).fetchone()
        if allowed is None:
            self._rejected()
            raise StaleCheckpointWrite("Execution ownership ended before the checkpoint could commit.")

    @contextmanager
    def _write(self, config: RunnableConfig) -> Iterator[None]:
        if config.get("configurable", {}).get("thread_id") != str(self._claim.run_id):
            self._rejected()
            raise StaleCheckpointWrite("Checkpoint thread does not belong to the claimed run.")
        with self.lock, self._connection.transaction():
            self._guard()
            yield
            self._guard()

    def put(
        self, config: RunnableConfig, checkpoint: Checkpoint, metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        with self._write(config):
            stamped = dict(metadata)
            stamped["voyagemind_execution_attempt"] = self._claim.attempt
            return super().put(config, checkpoint, stamped, new_versions)  # type: ignore[arg-type]

    def put_writes(
        self, config: RunnableConfig, writes: Sequence[tuple[str, Any]], task_id: str, task_path: str = "",
    ) -> None:
        with self._write(config):
            super().put_writes(config, writes, task_id, task_path)

    def delete_thread(self, thread_id: str) -> None:
        raise StaleCheckpointWrite("Execution workers cannot remove checkpoint history.")


def product_checkpointer(
    connection: psycopg.Connection[dict[str, Any]], run_id: str,
) -> FencedPostgresSaver | None:
    claim = current_claim()
    if claim is None:
        return None
    if claim.model is not AgentRun or str(claim.run_id) != run_id:
        raise StaleCheckpointWrite("Requested checkpoint does not match the current execution.")
    # Direct unit/research harnesses may build their own schema instead of
    # starting the dispatcher. Product dispatch initializes it up front.
    return FencedPostgresSaver(connection, claim)

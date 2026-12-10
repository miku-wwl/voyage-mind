"""Private execution subprocess. Standard input and output carry bounded control frames."""

from __future__ import annotations

import importlib
import json
import logging
import os
import sys
from queue import Queue
from threading import Lock, Thread
from uuid import UUID


def main() -> None:
    # Give child libraries and any processes they launch ordinary stderr.
    # Only the private protocol writer inherits this duplicate of stdout.
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

    from app.execution.boundaries import ControlMessage, ExecutionBoundaryOverrun, report_operations
    from app.execution.lifecycle import ExecutionClaim, bind_claim
    from app.execution.worker import execute_claim
    from app.persistence.db import engine
    from app.persistence.models import AgentRun, EvaluationRun
    from app.tools.providers import close_travel_providers

    execute = execute_claim
    if len(sys.argv) == 2:
        module, name = sys.argv[1].split(":", 1)
        execute = getattr(importlib.import_module(module), name)
    logger = logging.getLogger(__name__)
    inbox: Queue[ExecutionClaim | None] = Queue(maxsize=1)
    write_lock = Lock()

    def report(message: ControlMessage) -> None:
        with write_lock:
            print(json.dumps(message), file=protocol, flush=True)

    def read_commands() -> None:
        try:
            for frame in sys.stdin:
                item = json.loads(frame)
                if item is None:
                    inbox.put(None)
                    return
                inbox.put(ExecutionClaim(
                    AgentRun if item["type"] == "planning" else EvaluationRun,
                    UUID(item["run_id"]), item["attempt"],
                    UUID(item["trip_id"]) if item["trip_id"] is not None else None,
                    item["deadline_seconds"],
                ))
        except (OSError, ValueError, TypeError, KeyError):
            pass
        # EOF is also delivered while the main thread is blocked in a tool.
        # Normal drain uses a null frame and is handled by the execution loop.
        os._exit(1)

    Thread(target=read_commands, name="voyagemind-parent-watch", daemon=True).start()
    try:
        while (claim := inbox.get()) is not None:
            outcome = "done"
            try:
                with bind_claim(claim), report_operations(report):
                    execute(claim)
            except ExecutionBoundaryOverrun as exc:
                report(("timeout", 0, exc.kind, 0))
                return
            except Exception as exc:
                outcome = "crashed"
                logger.warning(
                    "execution_exit run_id=%s attempt=%d class=%s",
                    claim.run_id, claim.attempt, type(exc).__name__,
                )
            report((outcome, 0, "", 0))
            if outcome == "crashed":
                return
    finally:
        close_travel_providers()
        engine.dispose()
        protocol.close()


if __name__ == "__main__":
    main()

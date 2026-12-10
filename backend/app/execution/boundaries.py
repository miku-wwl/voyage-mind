from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import count

ControlMessage = tuple[str, int, str, float]
Reporter = Callable[[ControlMessage], None]
_report: ContextVar[Reporter | None] = ContextVar("execution_watchdog_reporter", default=None)
_ids = count()


def stale_write_reporter() -> Callable[[], None]:
    reporter = _report.get()

    def rejected() -> None:
        if reporter is not None:
            reporter(("stale_write", 0, "", 0))

    return rejected


class ExecutionBoundaryOverrun(BaseException):
    """Leave the job rather than convert an expired operation into a graph result."""

    def __init__(self, kind: str) -> None:
        self.kind = kind


@contextmanager
def report_operations(reporter: Reporter) -> Iterator[None]:
    token = _report.set(reporter)
    try:
        yield
    finally:
        _report.reset(token)


@contextmanager
def operation_limit(kind: str, seconds: float) -> Iterator[None]:
    reporter = _report.get()
    if reporter is None:
        yield
        return
    sequence = next(_ids)
    deadline = time.monotonic() + seconds
    reporter(("begin", sequence, kind, deadline))
    try:
        yield
    finally:
        finished = time.monotonic()
        reporter(("end", sequence, kind, finished))
        if finished >= deadline:
            raise ExecutionBoundaryOverrun(kind)

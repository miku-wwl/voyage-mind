"""Process-local wakeup hints. PostgreSQL and periodic polls remain authoritative."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, Lock

dispatch_wakeup = Event()
_lock = Lock()
_listeners: dict[asyncio.AbstractEventLoop, asyncio.Event] = {}


@contextmanager
def event_notifications() -> Iterator[None]:
    loop = asyncio.get_running_loop()
    with _lock:
        _listeners[loop] = asyncio.Event()
    try:
        yield
    finally:
        with _lock:
            _listeners.pop(loop, None)


def notify_events() -> None:
    with _lock:
        listeners = tuple(_listeners.items())
    for loop, _ in listeners:
        try:
            loop.call_soon_threadsafe(_pulse, loop)
        except RuntimeError:
            continue

def _pulse(loop: asyncio.AbstractEventLoop) -> None:
    with _lock:
        previous = _listeners.get(loop)
        if previous is not None:
            _listeners[loop] = asyncio.Event()
    if previous is not None:
        previous.set()



def notify_queued() -> None:
    dispatch_wakeup.set()
    notify_events()


def listen_for_events() -> asyncio.Event | None:
    """Take a pulse snapshot before querying committed database rows."""
    loop = asyncio.get_running_loop()
    with _lock:
        return _listeners.get(loop)


async def wait_for_events(event: asyncio.Event | None, fallback: float) -> None:
    if event is None:
        await asyncio.sleep(fallback)
        return
    try:
        await asyncio.wait_for(event.wait(), timeout=fallback)
    except TimeoutError:
        return

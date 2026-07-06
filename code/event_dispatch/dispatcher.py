"""A bounded, back-pressured async event dispatcher.

The pattern behind a production trading runtime's market-data path, generalized and stripped
of the trading domain. A single consumer drains a **bounded** queue and invokes a handler per
event, with three properties that a naive `while True: await handler(await q.get())` loop lacks:

  1. **Back-pressure** — the queue is bounded; when full, the submit side applies an explicit
     policy (`block` / `drop` / `reject`) and *counts* what it shed, instead of growing memory
     without limit or blocking invisibly.
  2. **Per-event error isolation** — a handler exception is caught and counted; one bad event
     does not tear down the consumer loop (the classic "one NaN kills the whole runtime" bug).
  3. **Error budget → clean stop** — if errors exceed a budget, the dispatcher trips a
     kill-switch and stops *cleanly and observably*, rather than crash-looping or silently
     wedging.

Everything is counted (`dispatched / errors / dropped / rejected`) so "correctly idle" is
distinguishable from "silently broken". Standard library only.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Generic, TypeVar

E = TypeVar("E")
Handler = Callable[[E], Awaitable[None]]

FullPolicy = str  # "block" | "drop" | "reject"


class BoundedEventDispatcher(Generic[E]):
    def __init__(
        self,
        handler: Handler[E],
        *,
        maxsize: int = 1000,
        full_policy: FullPolicy = "block",
        max_errors: int = 100,
        idle_poll_seconds: float = 0.05,
    ) -> None:
        if full_policy not in ("block", "drop", "reject"):
            raise ValueError(f"full_policy must be block/drop/reject, got {full_policy!r}")
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        self._handler = handler
        self._queue: asyncio.Queue[E] = asyncio.Queue(maxsize=maxsize)
        self._full_policy = full_policy
        self._max_errors = max_errors
        self._idle_poll = idle_poll_seconds
        self._stopped = asyncio.Event()
        # Observable counters.
        self.dispatched = 0
        self.errors = 0
        self.dropped = 0
        self.rejected = 0
        self.killed = False
        self.kill_reason: str | None = None

    @property
    def queue_depth(self) -> int:
        return self._queue.qsize()

    async def submit(self, event: E) -> bool:
        """Enqueue an event, applying the back-pressure policy. Returns True if accepted."""
        if self._stopped.is_set():
            self.rejected += 1
            return False
        if self._full_policy == "block":
            await self._queue.put(event)
            return True
        try:
            self._queue.put_nowait(event)
            return True
        except asyncio.QueueFull:
            if self._full_policy == "drop":
                self.dropped += 1
            else:  # "reject"
                self.rejected += 1
            return False

    async def run_forever(self) -> None:
        """Single-consumer loop. Survives handler errors; stops cleanly on the error budget."""
        while not self._stopped.is_set():
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=self._idle_poll)
            except asyncio.TimeoutError:
                continue  # re-check the stop flag on an idle queue
            try:
                await self._handler(event)
                self.dispatched += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — per-event isolation is the point
                self.errors += 1
                if self.errors >= self._max_errors:
                    self.killed = True
                    self.kill_reason = f"error budget exceeded ({self.errors} >= {self._max_errors}): {exc}"
                    self._stopped.set()
            finally:
                self._queue.task_done()

    async def drain(self) -> None:
        """Await until every submitted event has been handled (queue empty + all task_done)."""
        await self._queue.join()

    def stop(self) -> None:
        self._stopped.set()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

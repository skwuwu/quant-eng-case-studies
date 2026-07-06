"""Tests for the bounded event dispatcher. Run: python -m unittest test_dispatcher.py"""
from __future__ import annotations

import asyncio
import unittest

from dispatcher import BoundedEventDispatcher


def run(coro):
    return asyncio.run(coro)


class DispatcherTest(unittest.TestCase):
    def test_dispatches_every_event(self) -> None:
        async def scenario() -> BoundedEventDispatcher:
            seen: list[int] = []

            async def handler(e: int) -> None:
                seen.append(e)

            d = BoundedEventDispatcher(handler, maxsize=1000)
            task = asyncio.create_task(d.run_forever())
            for i in range(500):
                await d.submit(i)
            await d.drain()
            d.stop()
            await task
            self.assertEqual(500, len(seen))
            return d

        d = run(scenario())
        self.assertEqual(500, d.dispatched)
        self.assertEqual(0, d.errors)

    def test_handler_error_is_isolated_not_fatal(self) -> None:
        async def scenario() -> BoundedEventDispatcher:
            async def handler(e: int) -> None:
                if e % 10 == 0:
                    raise ValueError("bad event")

            d = BoundedEventDispatcher(handler, maxsize=1000, max_errors=1000)
            task = asyncio.create_task(d.run_forever())
            for i in range(100):
                await d.submit(i)
            await d.drain()
            d.stop()
            await task
            return d

        d = run(scenario())
        self.assertEqual(10, d.errors)       # every 10th raised
        self.assertEqual(90, d.dispatched)   # the rest still dispatched
        self.assertFalse(d.killed)           # under budget → survives

    def test_error_budget_trips_clean_kill(self) -> None:
        async def scenario() -> BoundedEventDispatcher:
            async def handler(e: int) -> None:
                raise RuntimeError("always fails")

            d = BoundedEventDispatcher(handler, maxsize=1000, max_errors=3)
            task = asyncio.create_task(d.run_forever())
            for i in range(50):
                await d.submit(i)
            await asyncio.wait_for(task, timeout=2.0)  # stops itself once the budget trips
            return d

        d = run(scenario())
        self.assertTrue(d.killed)
        self.assertEqual(3, d.errors)
        self.assertIn("error budget exceeded", d.kill_reason or "")

    def test_backpressure_reject_and_drop_policies(self) -> None:
        async def scenario() -> tuple[BoundedEventDispatcher, BoundedEventDispatcher]:
            async def slow(e: int) -> None:
                await asyncio.sleep(1.0)  # never drains during the test

            # Fill a size-2 queue past capacity WITHOUT starting the consumer.
            reject = BoundedEventDispatcher(slow, maxsize=2, full_policy="reject")
            accepted = [await reject.submit(i) for i in range(5)]
            self.assertEqual([True, True, False, False, False], accepted)
            self.assertEqual(3, reject.rejected)

            drop = BoundedEventDispatcher(slow, maxsize=2, full_policy="drop")
            for i in range(5):
                await drop.submit(i)
            self.assertEqual(3, drop.dropped)
            return reject, drop

        run(scenario())


if __name__ == "__main__":
    unittest.main()

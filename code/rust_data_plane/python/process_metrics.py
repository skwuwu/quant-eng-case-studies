"""Process GC / memory instrumentation — the metrics that matter for a latency-sensitive Python service.

RSS (leak/floor), per-generation GC collection counts (frequency), stop-the-world PAUSE duration (a GC
pause is a tail-latency spike; CPython does not expose it, so we time it via `gc.callbacks`), and an
allocation-churn proxy. `tracemalloc` is deliberately NOT used — it hooks every allocation and is far too
heavy for an always-on service. Observational only.

Generic reconstruction of a private system's live-runtime process metrics.
"""
from __future__ import annotations

import gc
import sys
import time
from collections import deque

_PAUSES: deque = deque(maxlen=1024)      # recent stop-the-world durations (ns), for tail percentiles
_GEN_PAUSE_NS = [0, 0, 0]
_GEN_PAUSE_MAX_NS = [0, 0, 0]
_GEN_PAUSE_COUNT = [0, 0, 0]
_GC_START_NS: dict[int, int] = {}
_INSTALLED = False


def _gc_callback(phase: str, info: dict) -> None:
    gen = int(info.get("generation", 0))
    if not 0 <= gen <= 2:
        return
    if phase == "start":
        _GC_START_NS[gen] = time.perf_counter_ns()
    elif phase == "stop":
        t0 = _GC_START_NS.pop(gen, None)
        if t0 is not None:
            dt = time.perf_counter_ns() - t0
            _PAUSES.append(dt)
            _GEN_PAUSE_NS[gen] += dt
            _GEN_PAUSE_COUNT[gen] += 1
            _GEN_PAUSE_MAX_NS[gen] = max(_GEN_PAUSE_MAX_NS[gen], dt)


def install_gc_pause_tracker() -> bool:
    """Install the gc.callbacks stop-the-world timer (idempotent; returns False if already installed)."""
    global _INSTALLED
    if _INSTALLED:
        return False
    gc.callbacks.append(_gc_callback)
    _INSTALLED = True
    return True


def _rss_bytes() -> int | None:
    try:
        import psutil
        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001 - psutil optional; the GC metrics are stdlib-only
        return None


def process_metrics() -> dict:
    """A cheap cumulative snapshot; the caller diffs successive snapshots for rate signals."""
    stats = gc.get_stats()
    durations_ms = sorted(d / 1e6 for d in _PAUSES)
    n = len(durations_ms)
    p99 = durations_ms[min(n - 1, int(0.99 * n))] if n else 0.0
    out = {
        "gc_collections": [int(s.get("collections", 0)) for s in stats],
        "gc_pause_count": list(_GEN_PAUSE_COUNT),
        "gc_pause_total_ms": [round(x / 1e6, 3) for x in _GEN_PAUSE_NS],
        "gc_pause_max_ms": [round(x / 1e6, 3) for x in _GEN_PAUSE_MAX_NS],
        "gc_pause_recent_p99_ms": round(p99, 3),
        "allocated_blocks": sys.getallocatedblocks(),
    }
    rss = _rss_bytes()
    if rss is not None:
        out["rss_mb"] = round(rss / 1e6, 1)
    return out

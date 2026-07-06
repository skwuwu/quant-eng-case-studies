# event-dispatch

A bounded, back-pressured **async event dispatcher** plus a **segmented, tail-focused latency
benchmark** — the pattern behind a production trading runtime's market-data path, generalized
and stripped of the trading domain. Standard library only.

## Dispatcher

A single consumer drains a **bounded** queue and calls a handler per event, with the three
properties a naive `while True: await handler(await q.get())` loop lacks:

- **Back-pressure** — bounded queue; a full queue applies an explicit policy (`block` / `drop` /
  `reject`) and *counts* what it sheds, instead of unbounded memory growth or invisible blocking.
- **Per-event error isolation** — a handler exception is caught and counted; one bad event does
  not tear down the loop (the classic "one NaN kills the whole runtime" failure).
- **Error budget → clean stop** — past a budget of errors it trips a kill-switch and stops
  cleanly and observably, rather than crash-looping or silently wedging.

Everything is counted (`dispatched / errors / dropped / rejected`, `killed` + reason) so
"correctly idle" is distinguishable from "silently broken".

## Benchmark

`benchmark.py` measures two segments independently, tail-focused (p50 / p99 / p99.9 / max /
stdev — because **average latency is meaningless**; a single spike is what loses a race):

1. **Decode/compute** — a synthetic per-event CPU stage.
2. **Enqueue → dispatch** — submit to the queue and measure the time until the consumer actually
   invokes the handler (the async plumbing: enqueue → wake → handler).

Timing uses `perf_counter_ns`, not `monotonic_ns` (whose Windows resolution is ~15.6 ms and reads
sub-millisecond deltas as 0). The lesson the benchmark encodes: instrument the **tail and the
segments**, not the mean — and don't chase nanoseconds a poll-interval-stale feed makes irrelevant.

```bash
python benchmark.py                     # print the segmented latency table
python -m unittest test_dispatcher.py   # dispatch / isolation / kill-budget / back-pressure
```

> Sanitized from a production system. See the write-ups
> [*Making a candle backtest honest*](../../case-studies/01-execution-realism-simulator.md) and
> the benchmarking philosophy referenced in the case studies.

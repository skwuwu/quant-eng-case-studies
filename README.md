# Quant Trading System — Engineering Case Studies

> **What this repository is.** This is a **generic, sanitized reconstruction of parts of a
> private production quant-trading system's infrastructure** — rewritten and redacted for public
> sharing. The proprietary trading strategies (alpha), infrastructure identifiers, and
> credentials are **not** included. It showcases the **systems engineering, execution modelling,
> data rigor, and operational discipline**, not the edge.

These are original write-ups authored for public sharing. They describe real problems and the
decisions behind them, generalized away from the private codebase they came from.

## The system (at a glance)

An asyncio Python platform that takes a trading idea through four runtime layers —
**data pipeline → backtest → shadow trading → live trading** — reusing a single event model so a
strategy's economics don't silently change between backtest and production. It runs a fleet of
isolated shadow-trading services against a live exchange feed and a time-series database, under a
strict "realism is opt-in and measured" discipline in the simulator.

## Case studies

1. **[Making a candle backtest honest](case-studies/01-execution-realism-simulator.md)** —
   closing the systematic optimism in a bar-level execution simulator (volume/participation caps,
   square-root market impact, liquidation friction, latency, stale-mark haircuts) behind opt-in,
   byte-identical-by-default knobs, plus a dual-mode slippage model that walks a real order book
   on demand.
2. **[A data pipeline that refuses to leak](case-studies/02-leakage-gated-data-pipeline.md)** —
   causal-by-construction feature joins, a mandatory leakage gate that rejects any dataset with
   look-ahead, and removing survivorship bias with a point-in-time universe.
3. **[Debugging a websocket that connected but delivered nothing](case-studies/03-debugging-silent-websocket.md)** —
   a "works locally, silent in production" data feed traced to two independent exchange quirks,
   and the validation discipline that caught a *premature* fix before it shipped.
4. **[A dormant crash-loop hiding in a deploy path](case-studies/04-deploy-safety-crashloop.md)** —
   an SRE postmortem of a schema-checksum guard that turned a harmless-looking change into a
   restart crash-loop, and the deploy rules derived from it.

## Runnable code

Generic, sanitized, **dependency-free** components (standard library only, with tests and a
runnable demo), each paired with a case study above. See [code/](code/).

- **[data-integrity](code/data_integrity/)** — a data-integrity toolkit: a **leakage gate**
  (timestamp causality + forbidden columns + value-level correlation) and **series checks**
  (ordering, gaps, bad-tick sanity). Makes corrupt or look-ahead data *fail to build*.
  `python example.py` · maps to case study #2.
- **[event-dispatch](code/event_dispatch/)** — a bounded, back-pressured async event dispatcher
  (per-event error isolation, error-budget kill-switch, counted back-pressure) plus a segmented,
  tail-focused latency benchmark (`perf_counter_ns`, p50/p99/p99.9/max/jitter).
  `python benchmark.py` · maps to case study #1.

## The process, briefly

The original system is governed by **living-contract documentation**: an architecture doc and a
defect tracker that must be updated in the same change as the code they describe, and a decision
log that records *why* — every non-trivial decision (context / decision / rationale /
alternatives) and every bug-fix postmortem (symptom / root cause / fix / prevention). A code
change that leaves those docs stale is treated as incomplete. That discipline is what lets a
codebase stay honest about its own limitations — each case study here corresponds to a tracked,
dated entry in that private system.

## Tech

Python · asyncio · pandas/pyarrow · Parquet data lake on S3 · TimescaleDB (Postgres) ·
websockets/REST exchange adapters · systemd on cloud VMs.

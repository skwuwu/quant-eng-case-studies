# Making a candle backtest honest

## Problem

A backtest is only useful if its fills resemble what the market would actually have done.
The bar-level (OHLCV candle) execution simulator I inherited had a family of *systematic
optimisms* that all pushed results in the same flattering direction:

- **No volume/participation cap.** Fill size was bounded by margin, position limits, lot step,
  and min-notional — but never by the volume the bar actually traded. A single candle could
  "fill" an order many times larger than anything that traded in that minute.
- **Frictionless liquidation.** Forced liquidations closed at the mark with no slippage or fee.
- **Zero latency.** An order could fill on the very bar that produced its signal.
- **Stale marks inflating equity.** Position value was marked at the last price with no
  staleness threshold, so a gap in the feed could quietly hold equity up.
- **A single flat slippage number** regardless of order size or book depth.

Individually each is defensible as a simplification. Together they make a strategy look better
than it is — and worse, they invalidate the *comparison* between strategies, because the ones
that trade larger or in thinner names are flattered most.

## Approach

Two principles drove the fix.

**1. Every realism change is opt-in and defaults to the old behavior.** Flipping these globally
would have silently invalidated every past result and every deterministic unit test. Instead
each fix is a config knob whose default reproduces the previous output byte-for-byte; the
*run/config entry points* (not the low-level primitives) opt in. This preserves reproducibility
and — crucially — lets me **measure the delta** each realism assumption is worth.

**2. Fills are bounded by what the bar could actually absorb.**

- **Participation cap:** a fill is limited to `rate × bar_volume`; the un-fillable remainder is
  dropped and *counted* (an observable metric), never silently absorbed. It is skipped when
  volume is unknown (e.g. a live feed reporting size 0), so it's backtest-only by construction.
- **Square-root market impact:** `impact_bps ∝ √(order_notional / reference_notional)` — the
  standard concave impact shape — added on top of the spread/slippage term.
- **Liquidation friction:** forced closes now pay a slippage + fee, so a blow-up costs what a
  blow-up costs.
- **Latency:** an order carries `execute_after = signal_ts + latency`, so it can only fill on a
  *later* event. The run loop is ordered **decide → fill-due-from-prior-ticks → submit**, which
  makes same-bar fills structurally impossible at any latency > 0.
- **Stale-mark haircut:** when the mark's age exceeds a threshold, the position's mark-to-market
  value is haircut, mirroring a conservative exchange valuation.

**3. Slippage has two modes behind one interface.** A cheap **candle mode** (average spread +
√-impact) sweeps the whole universe; a **book mode** walks the *real* reconstructed order book
for a chosen time window, loaded on demand. A router switches between them over one continuous
account, so I can run a coarse sweep and then "zoom in" on a suspicious window with true L2
depth without holding the whole book in memory.

## Outcome

The simulator now states its own fidelity honestly: each optimism is either fixed or is a knob
with a documented default and an observable counter for what it drops. Backtest-vs-shadow
divergence dropped because the shadow runtime *reuses the same simulator* against live events —
so the fills that a backtest predicts are the fills the paper book actually gets.

## What this demonstrates

- Turning vague "the backtest is too optimistic" intuition into a **named, individually-toggled,
  individually-measurable** set of defects.
- Respecting **reproducibility**: no change silently alters historical results or test output.
- **Microstructure literacy**: participation, concave impact, liquidation cost, latency ordering,
  mark staleness, and depth-aware slippage — and knowing which of these actually move a decision.

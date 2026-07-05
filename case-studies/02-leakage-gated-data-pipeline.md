# A data pipeline that refuses to leak

## Problem

In systematic trading, the most expensive bugs are the ones that make a backtest look
*brilliant*: look-ahead (using information that wouldn't have been available yet) and
survivorship (testing only on the assets that survived). Both inflate results silently and both
are easy to introduce with an innocent join or an innocent choice of symbol list.

I wanted the pipeline to make these two failure modes *hard to commit*, not merely something to
catch in review.

## Approach

**Causal-by-construction joins.** Market data arrives as 1-minute bars aggregated to coarser
intervals; auxiliary series (funding, open interest, a reference index) are joined by
forward-fill that only ever reads the last value at `timestamp <= bar_close`. Bars are aggregated
by clock-aligned bucket and a bar is emitted **only when it is complete** — never a partial bar
that would understate volume and realized volatility. Derived series (z-scores, log-changes) use
backward-looking windows only. The join is causal because the code cannot express a
forward-looking read, not because a reviewer remembered to check.

**A mandatory leakage gate.** The feature-store builder *refuses to return* a dataset that fails
an assertion pass:

- reject any feature whose source timestamp is after the bar close,
- forbid label-like columns (`label_*`, `future_*`, `target_*`) from entering the feature set,
- flag any feature with near-perfect correlation to the label (`|corr| > 0.999`) — the classic
  signature of an accidentally-leaked target.

Training-horizon labels (triple-barrier style) mark the truncated tail bars as
`insufficient_future` rather than silently fabricating a label. Because the gate is *in the build
path*, there is no "forgot to run the check" — a leaky frame simply never materializes.

**Removing survivorship at the data layer.** Hand-picking today's liquid names for a multi-year
backtest is survivorship *and* look-ahead selection. I replaced it with a **point-in-time
universe**: each symbol's tradable window is derived from real data presence and the exchange's
published listing date (captured by a daily snapshot job that also catches delistings), and the
set of names that *died* in-sample is enumerated and back-filled into the candidate lake — so a
backtest can be run over survivors *plus* the delisted, as it would have looked at the time.

**Gaps and ordering are surfaced, not swallowed.** A gap-checking reader accumulates a report of
missing bars (warn, or fail above a threshold); out-of-order reads from overlapping
re-downloads are detected and logged rather than silently inverting the series.

## Outcome

Leakage and survivorship went from "trust the author" to "the pipeline won't let you." The gate
has caught real mistakes (and, just as usefully, produced a couple of *false* alarms that were
worth investigating — e.g. a forward-fill that looked like a leak but was provably causal).

## What this demonstrates

- Designing so an **entire bug class is structurally excluded**, not caught case-by-case.
- Understanding the two canonical ways a quant backtest lies (look-ahead, survivorship) and
  closing both — the second at the *data* layer where it actually lives.
- Treating **data-quality observability** (gaps, ordering) as a first-class concern.

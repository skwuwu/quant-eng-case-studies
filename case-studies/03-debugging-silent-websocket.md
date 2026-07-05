# Debugging a websocket that connected but delivered nothing

## Problem

The USD-M futures market-data websocket (Binance's `fstream`) completed its TLS and upgrade
handshake — HTTP 101, connection open — and then delivered **zero** frames. The live futures
feed had been quietly falling back to REST polling for a long time. The standing theory was a
geographic/datacenter IP block on the cloud host, which had been used to justify a possible
(expensive) region migration.

A "connects fine, no data" symptom is a trap: it *looks* like a network problem, so people reach
for network fixes.

## Investigation

**Step 1 — disprove the geo-block.** I ran a raw websocket client from a local residential
connection using the exchange's *explicit* subscribe protocol (connect to the bare `/ws`
endpoint, then send a `SUBSCRIBE` message) rather than the combined-stream URL that works for the
spot venue. Real frames arrived immediately. So the venue was reachable and streaming — the
geo-block theory was wrong. **Quirk #1:** on this futures venue the combined-stream URL is
silently accepted but delivers nothing; it *requires* the explicit subscribe handshake.

**Step 2 — the premature fix.** I shipped the subscribe-protocol fix and validated it… through
the *real application streamer* this time, not a raw socket. It still delivered zero frames.
The raw-socket "breakthrough" had subscribed to a *different* stream than the application used.

**Step 3 — enumerate what actually streams.** I subscribed to several stream types at once and
also asked the server to list my subscriptions. The server confirmed all were subscribed — yet
the trade-aggregation stream the application consumed delivered **0 frames in 10s**, while the
raw-trade, book-ticker, and depth streams all streamed normally (hundreds of frames). **Quirk
#2:** this venue simply does not deliver the aggregated-trade stream to that subscription, even
though it acknowledges it. The raw-trade stream carries the same fields.

## Fix

Two independent, opt-in configuration changes: use the explicit subscribe protocol on the bare
endpoint, **and** consume the raw-trade stream (which parses through the same code path). Both
were validated *end-to-end through the production application streamer* — including a run from
the production host's own IP, which produced hundreds of parsed events in seconds and finally
buried the datacenter-IP theory.

## Lessons captured

- **A silent "101-then-nothing" socket is a protocol/stream symptom, not a connectivity one.**
  Verify assumptions on the *target* venue before concluding a network fault.
- **Validate through the real client, exercising the exact stream the app consumes.** A
  raw-socket probe of a *different* stream is how the first fix passed a test yet failed in
  production. This became a written prevention rule.
- A "we might need to migrate regions" decision was retired by an afternoon of disciplined
  probing — the actual cost was two config flags.

## What this demonstrates

- **Root-cause discipline** under a misleading symptom, including catching my *own* premature
  fix before it shipped.
- Turning a fix into a **reusable prevention rule**, not just a patch.
- Comfort at the protocol level (websocket subscribe semantics, per-venue stream quirks) and the
  judgment to weigh a cheap fix against an expensive migration.

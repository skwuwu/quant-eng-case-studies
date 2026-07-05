# A dormant crash-loop hiding in a deploy path

## Problem

Deploying the latest code to a production runtime — with an explicit "don't restart the service"
flag — nonetheless put the service into a **restart crash-loop**. The deploy was supposed to be
inert; it wasn't.

## Root cause

The runtime guards its core database schema with a checksum. On boot (when migrations are
enabled) it hashes the schema definition file and compares it to the recorded checksum; any
mismatch raises and exits non-zero. Under a `Restart=always` service unit, a non-zero exit is a
crash-loop.

Three things combined:

1. An earlier commit had made a **schema-identical** change to the DDL file — adding an
   idempotency clause (`if_not_exists`) that changes *no actual schema*, only the file's text.
   That still changes the checksum.
2. The mismatch lay **dormant** because the service simply hadn't restarted since.
3. The "don't restart" flag gave false comfort: a `Restart=always` unit loads new code on its
   *next* restart — which can happen at any moment (a crash, an OOM, a reboot, an operator
   action). The deployed code has to be safe to *run*, not merely "not restarted yet."

So a harmless-looking, schema-identical edit had planted a landmine that a completely unrelated
restart would eventually step on.

## Fix and the rules I derived

The immediate fix was to re-baseline the recorded checksum with a *guarded* single-row update
(no DDL re-run, because the schema content was genuinely unchanged). The durable fix was a set
of deploy rules, written down so the whole class can't recur:

- **Boot validates; migrations are a separate, gated step.** Run the service with schema
  migrations *disabled* on boot, so startup only *validates* the schema and can never trip the
  checksum guard or apply DDL. Apply migrations deliberately in the deploy pipeline, not on every
  boot. This single rule defuses the entire class.
- **"Don't restart" is not isolation.** Deployed code is picked up on the next restart, whenever
  that is. Never deploy code you wouldn't want every co-located service to run.
- **The deploy directory is shared.** A deploy affects every service that runs from it, on their
  next restart — not just the one you targeted.
- **When the box may be behind or the change touches schema, diff it first** and resolve the
  checksum *before* a restart can hit it.
- **After any deploy, prove the service survives a restart** in a controlled moment — rather than
  assuming the "don't restart" flag protected you.

## Outcome

The next deploy applied these rules: code was validated to be safe to *run*, the schema question
was resolved ahead of time, and I proved restart-survival deliberately (service active,
restart-count stable) instead of hoping. No crash-loop.

## What this demonstrates

- **Production SRE instinct:** understanding that idempotency ≠ identity to a checksum, that
  dormant faults are the dangerous ones, and that `Restart=always` changes the meaning of
  "deployed but not restarted."
- Converting one incident into **codified, class-eliminating rules** rather than a one-off fix.
- Designing boot to **fail safe** (validate-only) and treating migrations as an explicit,
  auditable step.

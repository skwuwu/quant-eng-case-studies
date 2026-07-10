"""O(chunk) k-way windowed merge — bound peak memory to the CHUNK size, not the total.

Merging several per-key ts-sorted streams into one globally ts-ordered sequence naively materializes
everything (O(total) memory). This does it in ts-range CHUNKS: it pulls each key's batches lazily,
finds the next chunk boundary (the (chunk_size+1)-th DISTINCT global timestamp), emits exactly the items
before it, and carries the overshoot (<= one batch/key). Peak resident memory is O(chunk + keys*batch),
independent of the total — the streaming profile with the throughput of a batch build.

`stream_merge_chunks` is byte-identical to `whole_batch_merge` (materialize-then-sort) when its chunks
are concatenated — that identity is the correctness gate. Buffer bloat from cross-key batch-size
imbalance is bounded by the caller's bounded batch size + a `max_buffer` backstop (raises, never OOMs).

Generic reconstruction of a private system's batched-streaming columnar builder.
"""
from __future__ import annotations

from bisect import bisect_left
from typing import Any, Iterable, Iterator


def whole_batch_merge(sources: dict[str, Iterable[list[tuple[int, Any]]]]) -> list[tuple[int, str, Any]]:
    """Reference oracle: materialize every item and sort by (ts, key-declaration-order). O(total) memory.
    `sources[key]` yields BATCHES (lists) of `(ts, value)`, ts-ascending within a key."""
    order = {k: i for i, k in enumerate(sources)}
    items: list[tuple[int, int, str, Any]] = []
    for k in sources:
        for batch in sources[k]:
            for ts, v in batch:
                items.append((ts, order[k], k, v))
    items.sort(key=lambda x: (x[0], x[1]))
    return [(ts, k, v) for ts, _o, k, v in items]


def stream_merge_chunks(
    sources: dict[str, Iterable[list[tuple[int, Any]]]],
    chunk_size: int,
    *,
    max_buffer: int | None = None,
) -> Iterator[list[tuple[int, str, Any]]]:
    """Yield the merge in ts-ordered CHUNKS (each spanning the next `chunk_size` DISTINCT global
    timestamps), holding only ~O(chunk_size + keys*batch). Concatenating the chunks == `whole_batch_merge`."""
    keys = list(sources)
    order = {k: i for i, k in enumerate(keys)}
    iters = {k: iter(sources[k]) for k in keys}
    pend: dict[str, list[tuple[int, Any]]] = {k: [] for k in keys}   # (ts, v), consumed from the front
    exhausted = {k: False for k in keys}
    cap = max_buffer if max_buffer is not None else max(chunk_size * 4, 10_000)

    def pull(k: str) -> bool:
        if exhausted[k]:
            return False
        try:
            batch = next(iters[k])
        except StopIteration:
            exhausted[k] = True
            return False
        pend[k].extend(batch)
        if len(pend[k]) > cap:
            raise BufferError(f"stream_merge buffer for {k!r} exceeded {cap} (batch too large / ts skew)")
        return True

    def peek_ts(k: str, i: int) -> int | None:
        while i >= len(pend[k]):
            if not pull(k):
                return None
        return pend[k][i][0]

    while True:
        # Find t_hi = the (chunk_size+1)-th distinct global ts from the current frontier (a transient
        # peek that pulls as needed). t_hi is EXCLUSIVE: the chunk is every item with ts < t_hi.
        pk = {k: 0 for k in keys}
        seen, last, t_hi, first = 0, None, None, None
        while True:
            cur = None
            for k in keys:
                t = peek_ts(k, pk[k])
                if t is not None and (cur is None or t < cur):
                    cur = t
            if cur is None:
                break
            if first is None:
                first = cur
            if cur != last:
                seen += 1
                last = cur
                if seen == chunk_size + 1:
                    t_hi = cur
                    break
            for k in keys:
                while peek_ts(k, pk[k]) == cur:
                    pk[k] += 1
        if first is None:
            break
        chunk: list[tuple[int, int, str, Any]] = []
        for k in keys:
            buf = pend[k]
            cut = len(buf) if t_hi is None else bisect_left([ts for ts, _ in buf], t_hi)
            for ts, v in buf[:cut]:
                chunk.append((ts, order[k], k, v))
            del buf[:cut]
        chunk.sort(key=lambda x: (x[0], x[1]))
        yield [(ts, k, v) for ts, _o, k, v in chunk]
        if t_hi is None:
            break

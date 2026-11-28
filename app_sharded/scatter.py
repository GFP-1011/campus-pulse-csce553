"""Scatter-gather layer: run one query on many shards in parallel, then merge.

Every read that is not keyed by one owner (post search, the global feed, totals)
goes through `scatter()`. Rules it enforces so each endpoint does not reinvent them:
  * the shards are queried in parallel, each with a statement timeout;
  * a shard that fails or times out is reported, not raised: the caller returns
    the other shards' rows with `partial: true` instead of an error;
  * merging is a k-way merge of per-shard sorted lists (`merge_top`).
"""
from __future__ import annotations

import heapq
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

import psycopg

from app_sharded.router import get_router

log = logging.getLogger("campus_pulse.scatter")

SCATTER_TIMEOUT_S = float(os.environ.get("M6_SCATTER_TIMEOUT_S", "2.0"))
_pool = ThreadPoolExecutor(max_workers=int(os.environ.get("M6_SCATTER_THREADS", "32")),
                           thread_name_prefix="scatter")


@dataclass
class Gathered:
    results: dict[str, Any] = field(default_factory=dict)   # shard -> fn(shard) result
    failed: dict[str, str] = field(default_factory=dict)    # shard -> error text
    ms: dict[str, float] = field(default_factory=dict)      # shard -> elapsed ms

    @property
    def partial(self) -> bool:
        return bool(self.failed)

    def meta(self) -> dict:
        return {"partial": self.partial, "shards_ok": sorted(self.results),
                "shards_failed": sorted(self.failed),
                "shard_ms": {s: round(v, 1) for s, v in sorted(self.ms.items())}}


def run_on(shard: str, sql: str, params: Iterable | dict, timeout_s: float | None = None):
    """One statement on one shard with a statement timeout, in ONE round trip.

    SET LOCAL and the query travel in a single simple-query message, which Postgres
    runs as one implicit transaction: the timeout applies to the query and ends
    with it, and it works through the transaction pooler. (An explicit
    BEGIN/SET/SELECT/COMMIT costs four round trips, about 300 ms to Supabase.)
    Returns the first column of the first row."""
    ms = int((timeout_s or SCATTER_TIMEOUT_S) * 1000)
    with get_router().conn(shard) as c:
        cur = psycopg.ClientCursor(c)  # client-side binding: multi-statement in one message
        cur.execute(f"set local statement_timeout = {ms}; " + sql, params)
        while cur.description is None and cur.nextset():
            pass
        row = cur.fetchone()
    return None if row is None else next(iter(row.values()))


def scatter(fn: Callable[[str], Any], shards: Iterable[str] | None = None,
            timeout_s: float | None = None) -> Gathered:
    """Call fn(shard) for every shard in parallel; never raises for a shard failure."""
    shards = list(shards) if shards is not None else sorted(get_router().pools)
    timeout_s = timeout_s or SCATTER_TIMEOUT_S
    out = Gathered()
    t0 = time.perf_counter()

    def timed(s):
        t = time.perf_counter()
        try:
            return fn(s)
        finally:
            out.ms[s] = (time.perf_counter() - t) * 1000

    futures = {_pool.submit(timed, s): s for s in shards}
    done, pending = wait(futures, timeout=timeout_s + 0.5)  # statement_timeout fires first
    for f in pending:
        s = futures[f]
        f.cancel()
        out.failed[s] = "timeout"
        out.ms.setdefault(s, (time.perf_counter() - t0) * 1000)
    for f in done:
        s = futures[f]
        try:
            out.results[s] = f.result()
        except Exception as e:  # noqa: BLE001 - one shard down must not fail the page
            out.failed[s] = type(e).__name__
            log.warning("shard %s failed in scatter: %s", s, e)
    return out


def merge_top(lists: Iterable[list], key: Callable[[Any], Any], k: int, skip: int = 0) -> list:
    """k-way merge of lists already sorted by `key` (ascending); rows skip..skip+k."""
    merged = heapq.merge(*lists, key=key)
    out = []
    for i, row in enumerate(merged):
        if i >= skip + k:
            break
        if i >= skip:
            out.append(row)
    return out


def ts(v: str | datetime) -> datetime:
    """jsonb timestamps come back as ISO strings; compare them as datetimes."""
    return v if isinstance(v, datetime) else datetime.fromisoformat(v)


def newest_key(row: dict):
    """Sort key for 'newest first, then id desc' as an ascending key."""
    return (-_us(ts(row["created_at"])), _neg_uuid(row["id"]))


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _us(d: datetime) -> int:  # exact integer microseconds (no float rounding)
    return (d - _EPOCH) // timedelta(microseconds=1)


def _neg_uuid(u) -> int:
    return -int(str(u).replace("-", ""), 16)

"""Transactional outbox for cross-shard writes.

The first write of a cross-shard operation (publish on the author's shard, follow
on the follower's shard) inserts an m6.outbox row in the SAME local transaction.
The API then delivers it right away (fast path) and marks it done. If the API
crashes, or the target shard is down, the row stays pending and the worker
delivers it later. Every delivery is idempotent (ON CONFLICT DO NOTHING / DELETE),
so delivering twice is harmless. No transaction ever spans two databases.
"""
from __future__ import annotations

import logging
import os
import threading
from collections import defaultdict

from app_sharded.router import get_router

log = logging.getLogger("campus_pulse.outbox")
POLL_S = float(os.environ.get("M6_OUTBOX_POLL_S", "2.0"))
MIN_AGE_S = float(os.environ.get("M6_OUTBOX_MIN_AGE_S", "5.0"))  # leave fresh rows to the fast path
MAX_ATTEMPTS_BACKOFF_S = 300


def _apply(kind: str, p: dict) -> None:
    """Deliver one outbox payload to the shard(s) it targets."""
    r = get_router()
    if kind == "fanout":
        by_shard: dict[str, list[str]] = defaultdict(list)
        for owner in p["owners"]:
            by_shard[r.shard_for(owner)].append(owner)
        for shard, owners in by_shard.items():
            with r.conn(shard) as c:
                c.execute("select m6.fanout(%s, %s, %s, %s, %s)",
                          (p["post_id"], p["author_id"], p["preview"], p["created_at"], owners))
    elif kind == "follow":
        with r.conn(r.shard_for(p["followee_id"])) as c:
            c.execute("insert into m6.followers (followee_id, follower_id) values (%s, %s) "
                      "on conflict do nothing", (p["followee_id"], p["follower_id"]))
    elif kind == "unfollow":
        with r.conn(r.shard_for(p["followee_id"])) as c:
            c.execute("delete from m6.followers where followee_id = %s and follower_id = %s",
                      (p["followee_id"], p["follower_id"]))
    else:
        raise ValueError(f"unknown outbox kind {kind}")


def deliver_now(source_shard: str, outbox_id: int | None, kind: str, payload: dict) -> bool:
    """Fast path, called by the API right after the first write commits.
    Returns False (and leaves the row pending for the worker) on failure."""
    if outbox_id is None:
        return True
    try:
        _apply(kind, payload)
    except Exception as e:  # noqa: BLE001 - the worker will retry
        log.warning("outbox %s/%s fast path failed: %s", source_shard, outbox_id, e)
        _mark_failed(source_shard, outbox_id, str(e))
        return False
    with get_router().conn(source_shard) as c:
        c.execute("update m6.outbox set done_at = now(), attempts = attempts + 1 where id = %s", (outbox_id,))
    return True


def _mark_failed(shard: str, outbox_id: int, err: str) -> None:
    try:
        with get_router().conn(shard) as c:
            c.execute(
                "update m6.outbox set attempts = attempts + 1, last_error = left(%s, 500), "
                "next_attempt_at = now() + least(%s, power(2, attempts + 1)) * interval '1 second' "
                "where id = %s", (err, MAX_ATTEMPTS_BACKOFF_S, outbox_id))
    except Exception:  # noqa: BLE001
        log.exception("could not record outbox failure")


def drain_shard(shard: str, batch: int = 100, min_age_s: float = MIN_AGE_S) -> dict:
    """Deliver pending rows of one shard. SKIP LOCKED lets several API workers run this."""
    done = failed = 0
    with get_router().conn(shard) as c, c.transaction():
        rows = c.execute(
            "select id, kind, payload from m6.outbox where done_at is null and next_attempt_at <= now() "
            "and created_at <= now() - %s * interval '1 second' "
            "order by id limit %s for update skip locked", (min_age_s, batch)).fetchall()
        for row in rows:
            try:
                _apply(row["kind"], row["payload"])
            except Exception as e:  # noqa: BLE001
                failed += 1
                c.execute(
                    "update m6.outbox set attempts = attempts + 1, last_error = left(%s, 500), "
                    "next_attempt_at = now() + least(%s, power(2, attempts + 1)) * interval '1 second' "
                    "where id = %s", (str(e), MAX_ATTEMPTS_BACKOFF_S, row["id"]))
                continue
            done += 1
            c.execute("update m6.outbox set done_at = now(), attempts = attempts + 1 where id = %s", (row["id"],))
    return {"delivered": done, "failed": failed}


def drain_all(min_age_s: float = MIN_AGE_S) -> dict:
    out = {}
    for shard in sorted(get_router().pools):
        try:
            out[shard] = drain_shard(shard, min_age_s=min_age_s)
        except Exception as e:  # noqa: BLE001 - a shard that is down is drained next round
            out[shard] = {"error": type(e).__name__}
    return out


class OutboxWorker(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="outbox-worker")
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.wait(POLL_S):
            try:
                drain_all()
            except Exception:  # noqa: BLE001
                log.exception("outbox worker round failed")

    def stop(self) -> None:
        self.stop_event.set()

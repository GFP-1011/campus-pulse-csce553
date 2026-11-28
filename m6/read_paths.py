#!/usr/bin/env python3
"""Latency of the read paths added after sharding, through the HTTP API.

  python m6/read_paths.py seed --posts 3000      # posts by the seeded users, with fan-out (direct SQL, batched)
  python m6/read_paths.py run  --base http://127.0.0.1:8602 --steps 1,8,32 --seconds 20

Paths measured (each a closed loop of distinct users):
  author  GET /api/users/{id}/posts   one shard, one round trip   (control)
  home    GET /api/feed               reader's shard, then each author's shard (2 sequential round trips)
  global  GET /api/messages           scatter to every shard in parallel, merge
  search  GET /api/search             scatter full-text search, merge by rank
  people  GET /api/users?q=           directory on shard_0, one round trip
Writes m6/results/reads/<label>.json and summary.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "m6"))
import shardctl  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from app_sharded.router import new_post_id  # noqa: E402

OUT = ROOT / "m6/results/reads"
WORDS = ("library exam coffee football parking lecture lab robot concert dorm pizza rain sunset bus quiz "
         "project deadline seminar startup hackathon chess yoga soccer music festival garden bike gym ramen "
         "physics calculus history poetry chemistry biology database network security cloud python career "
         "internship volunteer museum theater basketball tennis swim coding design art photo market").split()
TAGS = ("gameday finals campuslife food study club music sports research events weather housing jobs "
        "art tech science library coffee volunteer").split()
QUERIES = ["coffee", "exam library", "football", "robot lab", "pizza", "concert music", "parking",
           "hackathon", "database security", "rain", "\"study group\"", "yoga -gym", "career internship",
           "chess", "museum theater", "physics or chemistry"]
PEOPLE_Q = ["m6 user 01", "m6 user 1", "user 02", "m6 user 03", "user 004", "m6 user 0"]


def seed(posts: int, batch: int = 500, rnd_seed: int = 6553) -> None:
    rng = random.Random(rnd_seed)
    users = {}
    for s in shardctl.layout(2):
        with shardctl.connect(s) as c:
            users[s] = [r[0] for r in c.execute("select id from m6.users where email like 'm6.user%%'")]
    shard_of = {u: s for s, us in users.items() for u in us}
    everyone = [u for us in users.values() for u in us]
    start = datetime.now(timezone.utc) - timedelta(days=30)
    made = 0
    while made < posts:
        n = min(batch, posts - made)
        per: dict[str, list] = {s: [] for s in users}
        for i in range(n):
            author = rng.choice(everyone)
            body = " ".join(rng.choice(WORDS) for _ in range(rng.randint(6, 18)))
            if rng.random() < 0.3:
                body += " study group"
            body += " " + " ".join("#" + t for t in rng.sample(TAGS, rng.randint(1, 3)))
            tags = sorted({w[1:] for w in body.split() if w.startswith("#")})
            per[shard_of[author]].append((str(new_post_id(author)), str(author), body, tags))
        remote: dict[str, list] = {s: [] for s in users}
        for s, rows in per.items():
            if not rows:
                continue
            with shardctl.connect(s) as c:
                res = c.execute(
                    "select x.id, x.author, left(x.body, 80) as preview, r.post_created_at, r.remote_followers, r.outbox_id "
                    "from jsonb_to_recordset(%s) as x(id uuid, author uuid, body text, tags text[]) "
                    "cross join lateral m6.publish_post(x.id, x.author, x.body, x.tags) r",
                    (Jsonb([{"id": a, "author": b, "body": c_, "tags": t} for a, b, c_, t in rows]),)).fetchall()
                done = []
                for pid, author, preview, created, followers, oid in res:
                    by: dict[str, list] = {}
                    for f in followers or []:
                        by.setdefault(shardctl.shard_of(f, 2), []).append(str(f))
                    for t, owners in by.items():
                        remote[t].append({"post_id": str(pid), "author_id": str(author), "preview": preview,
                                          "created_at": created.isoformat(), "owners": owners})
                    if oid:
                        done.append(oid)
                for t, items in remote.items():
                    if not items:
                        continue
                    with shardctl.connect(t) as tc:
                        tc.execute("select count(m6.fanout(x.post_id, x.author_id, x.preview, x.created_at, "
                                   "array(select jsonb_array_elements_text(x.owners)::uuid))) "
                                   "from jsonb_to_recordset(%s) as x(post_id uuid, author_id uuid, preview text, "
                                   "created_at timestamptz, owners jsonb)", (Jsonb(items),))
                    remote[t] = []
                c.execute("update m6.outbox set done_at = now(), attempts = attempts + 1 where id = any(%s)", (done,))
        made += n
        print(f"seeded {made}/{posts} posts")
    for s in users:
        with shardctl.connect(s) as c:
            c.execute("analyze m6.posts; analyze m6.post_tags; analyze m6.feed_items; analyze m6.likes")
            print(s, c.execute("select count(*) from m6.posts").fetchone()[0], "posts,",
                  c.execute("select count(*) from m6.feed_items").fetchone()[0], "feed rows,",
                  c.execute("select pg_size_pretty(pg_database_size(current_database()))").fetchone()[0])


def call(base, path, token=None, body=None, method="GET", timeout=30):
    req = urllib.request.Request(base + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "csce553-m6-reads",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"null")
            return (time.perf_counter() - t0) * 1000, r.status, data
    except urllib.error.HTTPError as e:
        e.read()
        return (time.perf_counter() - t0) * 1000, e.code, None
    except Exception as e:  # noqa: BLE001
        return (time.perf_counter() - t0) * 1000, 0, type(e).__name__


def login_users(base, n):
    out = []
    for i in range(n):
        email = f"m6.user{i * 7 % 400:04d}@campuspulse.example"
        _, st, d = call(base, "/api/auth/login", body={"email": email, "password": shardctl.DEMO_PASSWORD}, method="POST")
        assert st == 200, (st, email)
        out.append({"token": d["access_token"], "id": d["user_id"], "shard": d["shard"]})
    return out


def path_for(kind, u, rng, authors):
    if kind == "author":
        return f"/api/users/{rng.choice(authors)}/posts?limit=20"
    if kind == "home":
        return "/api/feed?limit=20"
    if kind == "global":
        return "/api/messages?limit=20"
    if kind == "search":
        q = rng.choice(QUERIES)
        return "/api/search?" + urllib.parse.urlencode({"q": q, "sort": "newest" if rng.random() < 0.3 else "relevance"})
    return "/api/users?" + urllib.parse.urlencode({"q": rng.choice(PEOPLE_Q)})


def run_stage(base, kind, users, conc, seconds, warmup, authors):
    samples, lock = [], threading.Lock()
    stop_at = time.perf_counter() + warmup + seconds
    record_from = time.perf_counter() + warmup

    def loop(i):
        rng = random.Random(f"{kind}-{conc}-{i}")
        u = users[i]
        while (now := time.perf_counter()) < stop_at:
            ms, st, d = call(base, path_for(kind, u, rng, authors), u["token"])
            if now >= record_from:
                shard_ms = d.get("shard_ms") if isinstance(d, dict) else None
                with lock:
                    samples.append((ms, st, bool(isinstance(d, dict) and d.get("partial")), shard_ms))

    ts = [threading.Thread(target=loop, args=(i,)) for i in range(conc)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    ok = [s[0] for s in samples if s[1] == 200]
    q = statistics.quantiles(ok, n=100) if len(ok) >= 2 else [float("nan")] * 99
    shard_ms = {}
    for s in samples:
        for k, v in (s[3] or {}).items():
            shard_ms.setdefault(k, []).append(v)
    return {"kind": kind, "concurrency": conc, "seconds": seconds, "requests": len(samples), "ok": len(ok),
            "errors": len(samples) - len(ok), "partial": sum(s[2] for s in samples),
            "rps": round(len(ok) / seconds, 1), "p50_ms": round(q[49], 1), "p95_ms": round(q[94], 1),
            "p99_ms": round(q[98], 1), "mean_ms": round(statistics.fmean(ok), 1) if ok else None,
            "server_shard_p50_ms": {k: round(statistics.median(v), 1) for k, v in sorted(shard_ms.items())}}


def run(base, steps, seconds, warmup, kinds):
    OUT.mkdir(parents=True, exist_ok=True)
    users = login_users(base, max(steps))
    authors = [u["id"] for u in users]
    rows = []
    for kind in kinds:
        for conc in steps:
            r = run_stage(base, kind, users, conc, seconds, warmup, authors)
            r["utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            rows.append(r)
            (OUT / f"{kind}-c{conc}.json").write_text(json.dumps(r, indent=1))
            print(json.dumps(r))
    with (OUT / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != "server_shard_p50_ms"] + ["server_shard_p50_ms"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "server_shard_p50_ms": json.dumps(r["server_shard_p50_ms"])})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["seed", "run"])
    ap.add_argument("--posts", type=int, default=3000)
    ap.add_argument("--base", default="http://127.0.0.1:8602")
    ap.add_argument("--steps", default="1,8,32")
    ap.add_argument("--seconds", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--kinds", default="author,home,global,search,people")
    a = ap.parse_args()
    if a.cmd == "seed":
        seed(a.posts)
    else:
        run(a.base, [int(x) for x in a.steps.split(",")], a.seconds, a.warmup, a.kinds.split(","))


if __name__ == "__main__":
    main()

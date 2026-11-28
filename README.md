# Campus Pulse

A small campus social network built for **CSCE 553**: register, follow people, post, edit, like, comment, search posts and people, and read a campus-wide feed or a feed of the people you follow. The web page and external clients use the same JSON API. Class project with fake data only, **not a production service**.

## Milestones

| | What | Where |
|---|---|---|
| M1 | Baseline app on Render + Supabase | [`app/`](app/), [evidence](docs/M1-evidence.md) |
| M2 | Baseline performance measurements | [`m2/`](m2/) |
| M5 | Full-text post search | [`m5/`](m5/), [`sql/m5_search.sql`](sql/m5_search.sql) |
| M6 | Sharding across two Supabase databases, and fixing what sharding broke | [`app_sharded/`](app_sharded/), [`m6/`](m6/), [report (PDF)](m6/M6-sharding-report.pdf) |

`app_sharded/` is the current version. `app/` is the single-database baseline, which is what the Render URL still runs.

## Architecture (current)

```text
Browser / curl ──► FastAPI (app_sharded)
                     ├─ one shard:  user id ─► hash bucket (64) ─► shard   (my posts, likes, comments, follows)
                     ├─ all shards: scatter-gather, merge, sum totals      (post search, campus feed)
                     └─ outbox:     second half of cross-shard writes      (feed copies, follow edges)
                          │                                   │
                Supabase shard_0 (buckets 0–31)       Supabase shard_1 (buckets 32–63)
                + user directory (login, people search)
```

A user's posts, and the likes and comments on them, live on that user's shard. Reads that span shards ask every shard in parallel and return `"partial": true` if one does not answer. Section 7 of the M6 report explains each cross-shard path.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then fill in the connection strings
```

**Sharded app** (needs `SHARD_0_URL` and `SHARD_1_URL`, two Supabase projects):

```bash
python m6/shardctl.py setup --shards 2    # creates schema m6 on both shards (drops an existing one)
python m6/shardctl.py seed --shards 2     # 400 fake users: m6.user0000…0399@campuspulse.example
m6/serve.sh 2 2 8602                      # open http://127.0.0.1:8602  (API docs: /docs)
```

On shards that already hold data, use `python m6/shardctl.py migrate --shards 2` instead of `setup`. It only adds to the schema.

**Baseline app** (works with SQLite when `DATABASE_URL` is unset):

```bash
uvicorn app.main:app --reload             # open http://127.0.0.1:8000
```

## Tests

```bash
pytest -q
```

Tests that need PostgreSQL are skipped unless you point them at disposable databases. The schema is dropped and rebuilt on them:

```bash
M6_TEST_SHARD_0_URL=postgresql://… M6_TEST_SHARD_1_URL=postgresql://… pytest -q tests/test_sharded.py
python m6/smoke_test.py http://127.0.0.1:8602 smoke-local.json      # end-to-end, against a running server
```

## Deployment

The baseline app runs on Render (`render.yaml`, secret `DATABASE_URL`): <https://campus-pulse-csce553.onrender.com>. The free tier sleeps, so the first visit can take about a minute. The sharded app was run and measured from a lab server against the two Supabase projects.

## Demo accounts

All accounts are fake and use the course password `CampusPulseDemo!2026`. Don't reuse it anywhere.

- Baseline (Render): `alice.demo@campuspulse.example`, `bob.demo@…`, `carol.demo@…`
- Sharded: `m6.user0000@campuspulse.example` … `m6.user0399@campuspulse.example`

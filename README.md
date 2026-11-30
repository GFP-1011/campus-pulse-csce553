# Campus Pulse

A small campus social network built for **CSCE 553**: register, follow people, post, edit, like, comment, search posts and people, and read a campus-wide feed or a feed of the people you follow. The web page and external clients use the same JSON API. Class project with fake data only, **not a production service**.

## Milestones

| | What | Where |
|---|---|---|
| M1 | Baseline app on Render + Supabase | [`app/`](app/), [evidence](docs/M1-evidence.md) |
| M2 | Baseline performance measurements | [`m2/`](m2/) |
| Lab3 / M3 | AWS EC2 deployment and resource monitoring | [lab3/README.md](lab3/README.md), [report](lab3/m3-report.md) |
| M4 | Database scaling and query experiments | [m4/README.md](m4/README.md), [report](m4/m4-report.md) |
| M5 | Full-text post search | [`m5/`](m5/), [`sql/m5_search.sql`](sql/m5_search.sql) |
| M6 | Sharding across two Supabase databases, and fixing what sharding broke | [`app_sharded/`](app_sharded/), [`m6/`](m6/), [report (PDF)](m6/M6-sharding-report.pdf) |

`app_sharded/` is the current version. `app/` is the single-database baseline, which is what the Render URL still runs.

## Lab3: AWS EC2

Current migration instructions, systemd/Nginx configuration, database preflight, and 5/50/250-concurrency experiments are in [lab3/README.md](lab3/README.md). The M3 report compares AWS EC2 with the Render and Local measurements: [M3 report](lab3/m3-report.md). Detailed resource monitoring is in the [supplementary report](lab3/results/load-20260923/REPORT.md). The Render instructions below document the earlier baseline. `/health` checks the web process; `/ready` also checks database connectivity.

## M4: Database Scaling

Explicit one-, two-, and three-table APIs, isolated PostgreSQL datasets, and reproducible load tests are documented in [m4/README.md](m4/README.md).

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

The deployment contains fake course-only demo accounts. Use only course credentials and share deployment secrets through the approved private channel.

## API

All bodies and responses are JSON. Protected endpoints require `Authorization: Bearer <token>`.

| Method | Path | Auth? | Purpose |
|---|---|---:|---|
| `GET` | `/health` | No | Check that the service is running |
| `POST` | `/api/auth/register` | No | Register and return a bearer token |
| `POST` | `/api/auth/login` | No | Log in and return a bearer token |
| `POST` | `/api/auth/logout` | Yes | Revoke the current token |
| `GET` | `/api/users?q=alice` | Yes | Search users by name or email |
| `POST` | `/api/friends` | Yes | Add a user as a friend |
| `GET` | `/api/friends` | Yes | List friends |
| `POST` | `/api/messages` | Yes | Publish a text message |
| `GET` | `/api/messages` | Yes | Read the message feed |
| `PATCH` | `/api/messages/{id}` | Yes | Edit one's own message |
| `POST` | `/api/messages/{id}/like` | Yes | Like a message (idempotent) |

### Copy-paste curl examples

Set the deployed base URL (with no trailing slash):

Because the Render free instance may be asleep, allow approximately one minute for the first request to complete before running the remaining examples.

```bash
BASE_URL=https://campus-pulse-csce553.onrender.com
```

Health check:

```bash
curl -i "$BASE_URL/health"
```

Register (use a new fake email) or log in:

```bash
curl -s -X POST "$BASE_URL/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"$DEMO_USER_EMAIL\",\"password\":\"$DEMO_USER_PASSWORD\"}"
```

Copy the returned `access_token`, then set it without committing it anywhere:

```bash
TOKEN='PASTE_ACCESS_TOKEN_HERE'
```

Write operation—publish a message:

```bash
curl -s -X POST "$BASE_URL/api/messages" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"body":"Hello from the deployed Campus Pulse API!"}'
```

Read operation—list messages:

```bash
curl -s "$BASE_URL/api/messages" \
  -H "Authorization: Bearer $TOKEN"
```

Logout:

```bash
curl -s -X POST "$BASE_URL/api/auth/logout" \
  -H "Authorization: Bearer $TOKEN"
```

## Submission checklist

- [x] Public HTTPS UI loads outside the developer's laptop.
- [x] `/health` succeeds against the public URL.
- [x] GitHub repository is connected to the deployed Render service.
- [x] Supabase PostgreSQL is configured; deployed data persists after refresh.
- [x] All three demo users can log in through the UI and API.
- [x] Demo credentials are shared privately and `BASE_URL` is complete.
- [x] No `.env`, database password, real password, or bearer token is committed.
- [x] All README curl examples work against the public URL.
- [x] `docs/M1-evidence.md` contains the required screenshot and terminal output.

## Submission links

- Hosted application: <https://campus-pulse-csce553.onrender.com>
- GitHub repository: <https://github.com/GFP-1011/campus-pulse-csce553>
- Evidence note: [docs/M1-evidence.md](docs/M1-evidence.md)

The hosted application may require approximately one minute to start on the first visit because it runs on Render's free tier. Refresh the page after waiting if necessary.

## Course-use notice

This repository and its deployment are a CSCE 553 class baseline. They are isolated from production systems and use fake users and fake content. They may be load-tested in later course milestones.

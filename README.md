# Campus Pulse

Campus Pulse is a small social-media application built for **CSCE 553**. Users register, log in, follow people, publish, edit and search posts, like and comment, and read a campus-wide feed or a feed of the people they follow. The browser UI and external clients use the same JSON API. This is a class project, **not a production service**, and it contains fake data only.

## Which app is which

| Directory | What it is | Database |
|---|---|---|
| **`app_sharded/`** | **Current version (M6).** The social API on two hash-partitioned Supabase databases, with scatter-gather search and feeds, people search, comments, and the web page it serves. | `m6` schema on shard_0 + shard_1 |
| `app/` | M1–M5 single-database baseline (M5 added full-text post search). Kept as the "before" system for the M2/M5/M6 measurements; the Render deployment below still runs it. | `public` schema on one database |

Course write-ups: [m2/](m2/) (baseline performance), [m5/](m5/) (search), [m6/](m6/) (sharding; report: [m6/M6-sharding-report.pdf](m6/M6-sharding-report.pdf)).

## Sharded app (M6)

```text
Browser or curl
      │ HTTPS / JSON
      ▼
FastAPI (app_sharded) ── router: user id ─► md5 bucket (64) ─► bucket_map ─► shard
  ├─ one-shard paths: my session, my posts, one post, likes, comments, my follows
  ├─ scatter-gather:  post search, campus feed, totals  (all shards in parallel, merged)
  ├─ directory:       login, people search            (shard_0)
  └─ outbox worker:   cross-shard second writes (feed copies, follow edges)
      │                                   │
      ▼                                   ▼
 Supabase shard_0 (buckets 0–31)     Supabase shard_1 (buckets 32–63)
 + user_directory, bucket_map
```

**Where data lives.** A user, their sessions, their posts, the hashtags, likes and comments *on* their posts, and their side of each follow edge live on the user's shard. Feed copies live on the reader's shard. The directory (email → user id, display name) lives on shard_0. New post ids carry the author's bucket, so a post id alone routes to its shard.

**Reads that span shards** go through `app_sharded/scatter.py`: every shard is asked in parallel with a statement timeout, results are merged by `(rank, created_at, id)` or `(created_at, id)`, totals are summed, and if a shard does not answer the response says `"partial": true` instead of failing. See Section 7 of the M6 report for what broke after sharding and how each path was fixed.

### Run it

`.env` needs one connection string per shard (Supabase session pooler, port 5432; the app switches to the transaction pooler itself):

```bash
SHARD_0_URL=postgresql://postgres.<ref0>:<password>@aws-0-us-west-2.pooler.supabase.com:5432/postgres
SHARD_1_URL=postgresql://postgres.<ref1>:<password>@aws-0-us-west-2.pooler.supabase.com:5432/postgres
```

```bash
python m6/shardctl.py setup --shards 2     # DROPS and rebuilds schema m6 on both shards (includes migrate)
python m6/shardctl.py seed  --shards 2     # 400 fake users m6.user0000..0399@campuspulse.example, 40 follows each
python m6/shardctl.py migrate --shards 2   # additive, re-runnable schema upgrade on an existing layout
m6/serve.sh 2 2 8602                       # API + page on http://127.0.0.1:8602
python m6/smoke_test.py http://127.0.0.1:8602 smoke-local.json   # end-to-end check on both shards
python m6/shardctl.py reconcile --shards 2 # repair follow edges whose second write was lost
```

Seeded users use the fake course password `CampusPulseDemo!2026`.

### API (sharded)

All bodies and responses are JSON. Every endpoint except register, login, `/health` and the page requires `Authorization: Bearer <token>`. List endpoints return `{"items" | "results", "total", ...}` with a page number or a `next_cursor`.

| Method | Path | Shards | Purpose |
|---|---|---|---|
| `POST` | `/api/auth/register`, `/api/auth/login` | directory + user's | Get a bearer token (the token names the user's shard) |
| `POST` | `/api/auth/logout` | user's | Revoke the token |
| `POST` | `/api/messages` | author's (+ outbox to followers' shards) | Publish |
| `GET` | `/api/messages?cursor=` | all (scatter) | Campus feed, newest first, with total |
| `GET` | `/api/feed?cursor=` | reader's, then authors' | Posts by people I follow |
| `GET` | `/api/search?q=&sort=relevance\|newest&page=&tag=&author=` | all, or the author's | Full-text post search with total and hashtag facets |
| `GET` | `/api/users?q=&page=` | shard_0 directory | People search with total |
| `GET` / `PATCH` | `/api/messages/{id}` | post's | Read one post / edit your own |
| `POST` / `DELETE` | `/api/messages/{id}/like` | post's | Like / unlike |
| `GET` / `POST` | `/api/messages/{id}/comments` | post's | Read (oldest first, cursor) / write comments |
| `DELETE` | `/api/messages/{id}/comments/{cid}` | post's | Delete your own comment |
| `POST` / `DELETE` | `/api/follow`, `/api/follow/{user_id}` | both (outbox) | Follow / unfollow |
| `GET` | `/api/following` | user's + directory | People I follow |
| `GET` | `/api/users/{id}/posts` | that user's | A user's posts |
| `GET` | `/api/stats` | all (scatter) | Campus totals |

### Tests

```bash
pytest -q                                   # unit tests; DB tests are skipped
M6_TEST_SHARD_0_URL=postgresql://postgres@127.0.0.1:55430/postgres \
M6_TEST_SHARD_1_URL=postgresql://postgres@127.0.0.1:55431/postgres \
pytest -q tests/test_sharded.py             # two EMPTY, DISPOSABLE Postgres 17 databases (schema m6 is dropped)
```

## Baseline app (M1–M5, single database)

The rest of this README describes the original `app/` baseline and its Render deployment.

> **Render cold-start notice:** This application uses Render's free hosting tier. After a period of inactivity, the first visit may take approximately one minute while the service starts. If the page does not load immediately, please wait about one minute and refresh it.

```text
Browser or curl
      │ HTTPS / JSON
      ▼
FastAPI on Render ─────► Supabase PostgreSQL
  ├─ static HTML/CSS/JS
  ├─ authentication API
  └─ social API
```

FastAPI serves both the static UI and the HTTP API. SQLAlchemy sends all persistent data to PostgreSQL. Authentication uses opaque bearer tokens; only a SHA-256 hash of each token is stored in the `sessions` table. Passwords are hashed with Argon2.

### Local development

Python 3.11 or newer is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

For a quick local check, remove or comment out `DATABASE_URL` in `.env`; the application then uses a local SQLite file. SQLite is for development only. The deployed assignment must use PostgreSQL.

Start the server:

```bash
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. Interactive API documentation is at <http://127.0.0.1:8000/docs>.

Run tests:

```bash
pytest -q
```

### Supabase and Render deployment

1. Create a Supabase project dedicated to this course and copy its PostgreSQL connection string. Use the direct connection string when IPv6 is available, or the Supabase session-pooler string otherwise.
2. Create a GitHub repository and push this project. Confirm `.env` is not committed.
3. In Render, create a Blueprint/Web Service from that repository. `render.yaml` supplies the build, start, and health-check settings.
4. Set Render's secret `DATABASE_URL` environment variable to the Supabase connection string. The application accepts both `postgresql://...` and `postgres://...` and selects the psycopg driver automatically.
5. Deploy and check <https://campus-pulse-csce553.onrender.com/health> and <https://campus-pulse-csce553.onrender.com/docs>.
6. Create the three fake demo users. One option is to run the seed command locally while `.env` points to the Supabase database:

```bash
DEMO_USER_PASSWORD='REPLACE_WITH_A_FAKE_PASSWORD' python -m app.seed
```

Alternatively, register each demo account through the deployed UI/API. Never use a real personal password.

The application creates its tables on startup. For a course baseline this keeps deployment small; schema migrations can be introduced in a later milestone when the schema evolves.

### Demo accounts

| Email | Display name | Password |
|---|---|---|
| `alice.demo@campuspulse.example` | Alice Demo | `CampusPulseDemo!2026` |
| `bob.demo@campuspulse.example` | Bob Demo | `CampusPulseDemo!2026` |
| `carol.demo@campuspulse.example` | Carol Demo | `CampusPulseDemo!2026` |

These are fake course-only credentials. Do not reuse this password for any real account.

### API

All bodies and responses are JSON. Protected endpoints require `Authorization: Bearer <token>`.

| Method | Path | Auth? | Purpose |
|---|---|---:|---|
| `GET` | `/health` | No | Check that the service is running |
| `POST` | `/api/auth/register` | No | Register and return a bearer token |
| `POST` | `/api/auth/login` | No | Log in and return a bearer token |
| `POST` | `/api/auth/logout` | Yes | Revoke the current token |
| `GET` | `/api/users?q=alice` | Yes | Search users by name or email |
| `GET` | `/api/search?q=...` | Yes | Full-text post search (M5) |
| `POST` | `/api/friends` | Yes | Add a user as a friend |
| `GET` | `/api/friends` | Yes | List friends |
| `POST` | `/api/messages` | Yes | Publish a text message |
| `GET` | `/api/messages` | Yes | Read the message feed |
| `PATCH` | `/api/messages/{id}` | Yes | Edit one's own message |
| `POST` | `/api/messages/{id}/like` | Yes | Like a message (idempotent) |

#### Copy-paste curl examples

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
  -d '{"email":"alice.demo@campuspulse.example","password":"CampusPulseDemo!2026"}'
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

### Submission checklist

- [x] Public HTTPS UI loads outside the developer's laptop.
- [x] `/health` succeeds against the public URL.
- [x] GitHub repository is connected to the deployed Render service.
- [x] Supabase PostgreSQL is configured; deployed data persists after refresh.
- [x] All three demo users can log in through the UI and API.
- [x] README demo credentials and `BASE_URL` are complete.
- [x] No `.env`, database password, real password, or bearer token is committed.
- [x] All README curl examples work against the public URL.
- [x] `docs/M1-evidence.md` contains the required screenshot and terminal output.

### Submission links

- Hosted application: <https://campus-pulse-csce553.onrender.com>
- GitHub repository: <https://github.com/GFP-1011/campus-pulse-csce553>
- Evidence note: [docs/M1-evidence.md](docs/M1-evidence.md)

The hosted application may require approximately one minute to start on the first visit because it runs on Render's free tier. Refresh the page after waiting if necessary.

### Course-use notice

This repository and its deployments are a CSCE 553 class project. They are isolated from production systems and use fake users and fake content. They may be load-tested in later course milestones.

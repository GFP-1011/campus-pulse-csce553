"""Campus Pulse M6: the social API on N hash-partitioned Supabase databases.

Writes (lecture Step 9): register = directory row, then user row on its shard;
publish = one publish_post() call on the author's shard (which also records the
remote feed copies in m6.outbox), then the copies are delivered to each other
shard; like = one row on the post author's shard; follow = following row + outbox
row on the follower's shard, then the followers row on the followee's shard.
Reads (Step 10): login looks up the directory once; the token carries the shard,
so every per-user page is a one-shard query.

Reads that are NOT keyed by one owner go through the scatter-gather layer
(app_sharded/scatter.py): post search, the global newest-posts feed, totals.
People search uses the directory on shard_0 as a global secondary index.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import Body, Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pwdlib import PasswordHash
from pydantic import BaseModel, EmailStr, Field

from app_sharded import outbox
from app_sharded.router import DIRECTORY, get_router, new_post_id
from app_sharded.scatter import merge_top, newest_key, run_on, scatter, ts

log = logging.getLogger("campus_pulse")
password_hash = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
SESSION_TTL = timedelta(hours=24)
TAG_RE = re.compile(r"#(\w{1,40})")
STATIC = Path(__file__).resolve().parent / "static"
SEARCH_PAGE_SIZE = 20
SEARCH_MAX_PAGE = 50
PEOPLE_PAGE_SIZE = 20


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_router()
    worker = None
    if os.environ.get("M6_OUTBOX_WORKER", "1") != "0":
        worker = outbox.OutboxWorker()
        worker.start()
    yield
    if worker:
        worker.stop()
    get_router().close()


app = FastAPI(title="Campus Pulse M6 (sharded)", version="6.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------- schemas ----------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class PostIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class LikeIn(BaseModel):
    # Optional routing hint. New post ids carry the author's bucket, and older
    # ones are found by asking every shard, so the page can send only the id.
    author_id: uuid.UUID | None = None


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class FollowIn(BaseModel):
    user_id: uuid.UUID


class CurrentUser(BaseModel):
    id: uuid.UUID
    display_name: str
    shard: str


# ---------- helpers ----------
def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(shard: str, user_id: uuid.UUID) -> str:
    raw = f"{shard}.{secrets.token_urlsafe(32)}"  # the token names its shard
    with get_router().conn(shard) as c:
        c.execute(
            "insert into m6.sessions (token_hash, user_id, expires_at) values (%s, %s, %s)",
            (hash_token(raw), user_id, datetime.now(timezone.utc) + SESSION_TTL),
        )
    return raw


_auth_cache: dict[str, tuple[float, CurrentUser]] = {}
_auth_lock = threading.Lock()
AUTH_CACHE_S = float(os.environ.get("M6_AUTH_CACHE_S", "30"))


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> CurrentUser:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token",
                                 headers={"WWW-Authenticate": "Bearer"})
    if cred is None or cred.scheme.lower() != "bearer":
        raise unauthorized
    token = cred.credentials
    now = time.monotonic()
    with _auth_lock:
        hit = _auth_cache.get(token)
    if hit and hit[0] > now:
        return hit[1]
    shard = token.split(".", 1)[0]
    if shard not in get_router().pools:
        raise unauthorized
    with get_router().conn(shard) as c:
        row = c.execute(
            "select u.id, u.display_name from m6.sessions s join m6.users u on u.id = s.user_id "
            "where s.token_hash = %s and s.expires_at > now()",
            (hash_token(token),),
        ).fetchone()
    if row is None:
        raise unauthorized
    user = CurrentUser(id=row["id"], display_name=row["display_name"], shard=shard)
    with _auth_lock:
        _auth_cache[token] = (now + AUTH_CACHE_S, user)
    return user


def card(row: dict) -> dict:
    """One post as the page shows it (same shape from every endpoint)."""
    return {
        "id": str(row["id"]),
        "author_id": str(row["author_id"]),
        "author": {"id": str(row["author_id"]), "display_name": row["author_name"]},
        "body": row["body"],
        "created_at": ts(row["created_at"]).isoformat(),
        "updated_at": ts(row["updated_at"]).isoformat() if row.get("updated_at") else None,
        "tags": row.get("tags") or [],
        "like_count": int(row.get("like_count") or 0),
        "liked_by_me": bool(row.get("liked_by_me")),
        "comment_count": int(row.get("comment_count") or 0),
    }


def encode_cursor(row: dict) -> str:
    raw = json.dumps([ts(row["created_at"]).isoformat(), str(row["id"])]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime | None, uuid.UUID | None]:
    if not cursor:
        return None, None
    try:
        created, pid = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(created), uuid.UUID(pid)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "Invalid cursor")


def locate_post(post_id: uuid.UUID, author_hint: uuid.UUID | None = None) -> tuple[str, uuid.UUID]:
    """(shard, author_id) of a post. Uses the hint or the id's bucket when it can;
    a legacy id is looked up on every shard in parallel (keyed scatter)."""
    r = get_router()
    if author_hint is not None:
        shards = [r.shard_for(author_hint)]
    elif (s := r.shard_for_post(post_id)) is not None:
        shards = [s]
    else:
        shards = sorted(r.pools)
    g = scatter(lambda s: run_on(s, "select author_id from m6.posts where id = %s", (post_id,)), shards)
    for s, author in g.results.items():
        if author is not None:
            return s, author
    if g.failed:
        raise HTTPException(503, f"Shard unavailable: {', '.join(sorted(g.failed))}")
    raise HTTPException(404, "Post not found")


def post_card_on(shard: str, post_id: uuid.UUID, viewer: uuid.UUID) -> dict:
    with get_router().conn(shard) as c:
        row = c.execute("select * from m6.post_cards(array[%s]::uuid[], %s)", (post_id, viewer)).fetchone()
    if row is None:
        raise HTTPException(404, "Post not found")
    return card(row)


def names_for(user_ids: list) -> dict[str, str]:
    """Display names from the directory (shard_0): one query for any number of users."""
    if not user_ids:
        return {}
    with get_router().conn(DIRECTORY) as c:
        rows = c.execute("select user_id, display_name from m6.user_directory where user_id = any(%s)",
                         (list(user_ids),)).fetchall()
    return {str(r["user_id"]): r["display_name"] for r in rows}


# ---------- pages ----------
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "shards": sorted(get_router().pools)}


# ---------- auth ----------
@app.post("/api/auth/register", status_code=201)
def register(p: RegisterIn):
    r = get_router()
    email = str(p.email).strip().lower()
    name = p.display_name.strip()
    # A · reserve the email on the directory; the database makes the uuid. The
    #     directory row also carries the display name for people search.
    with r.conn(DIRECTORY) as c:
        try:
            row = c.execute(
                "insert into m6.user_directory (email, display_name) values (%s, %s) returning user_id",
                (email, name)).fetchone()
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "An account with that email already exists")
    uid = row["user_id"]
    shard = r.shard_for(uid)
    pw = password_hash.hash(p.password)

    # B · insert the user on the shard returned by A; retry B with the SAME id
    def insert_user():
        with r.conn(shard) as c:
            c.execute(
                "insert into m6.users (id, email, display_name, password_hash) values (%s,%s,%s,%s) "
                "on conflict (id) do nothing",
                (uid, email, name, pw),
            )

    for i in range(3):
        try:
            insert_user()
            break
        except psycopg.OperationalError:
            if i == 2:
                raise
            time.sleep(0.2 * (i + 1))
    user = {"id": str(uid), "display_name": name, "email": email}
    return {"access_token": new_session(shard, uid), "user_id": uid, "shard": shard, "user": user}


@app.post("/api/auth/login")
def login(p: LoginIn):
    r = get_router()
    with r.conn(DIRECTORY) as c:
        d = c.execute(
            "select d.user_id, m.shard from m6.user_directory d "
            "join m6.bucket_map m on m.bucket = m6.shard_bucket(d.user_id) where d.email = %s",
            (str(p.email).strip().lower(),),
        ).fetchone()
    if d is None:
        raise HTTPException(401, "Incorrect email or password")
    with r.conn(d["shard"]) as c:
        u = c.execute("select password_hash, display_name, email from m6.users where id = %s",
                      (d["user_id"],)).fetchone()
    if u is None or not password_hash.verify(p.password, u["password_hash"]):
        raise HTTPException(401, "Incorrect email or password")
    user = {"id": str(d["user_id"]), "display_name": u["display_name"], "email": u["email"]}
    return {"access_token": new_session(d["shard"], d["user_id"]), "user_id": d["user_id"],
            "shard": d["shard"], "user": user}


@app.post("/api/auth/logout")
def logout(cred: HTTPAuthorizationCredentials | None = Depends(bearer),
           user: CurrentUser = Depends(current_user)):
    with get_router().conn(user.shard) as c:
        c.execute("delete from m6.sessions where token_hash = %s", (hash_token(cred.credentials),))
    with _auth_lock:  # other API processes drop it when their cache entry expires
        _auth_cache.pop(cred.credentials, None)
    return {"message": "Logged out"}


@app.get("/api/me")
def me(user: CurrentUser = Depends(current_user)):
    return user


# ---------- posts ----------
@app.post("/api/messages", status_code=201)
def publish(p: PostIn, user: CurrentUser = Depends(current_user)):
    r = get_router()
    body = p.body.strip()
    post_id = new_post_id(user.id)  # made by the app, routes by itself
    tags = sorted({t.lower() for t in TAG_RE.findall(body)})[:10]
    with r.conn(user.shard) as c:
        row = c.execute(
            "select post_created_at, remote_followers, outbox_id from m6.publish_post(%s, %s, %s, %s)",
            (post_id, user.id, body, tags),
        ).fetchone()
    remote = row["remote_followers"] or []
    copies = Counter(r.shard_for(f) for f in remote)
    delivered = outbox.deliver_now(user.shard, row["outbox_id"], "fanout", {
        "post_id": str(post_id), "author_id": str(user.id), "preview": body[:80],
        "created_at": row["post_created_at"].isoformat(), "owners": [str(f) for f in remote]})
    return {"id": post_id, "author_id": user.id, "created_at": row["post_created_at"], "tags": tags,
            "remote_copies": dict(copies), "copies_delivered": delivered}


@app.get("/api/messages")
def global_feed(limit: int = Query(20, ge=1, le=100), cursor: str | None = None,
                user: CurrentUser = Depends(current_user)):
    """Newest posts on the whole campus: every shard returns its newest `limit`
    posts before the cursor; merge by (created_at, id); total = sum of counts."""
    before_c, before_id = decode_cursor(cursor)
    g = scatter(lambda s: run_on(s, "select m6.recent_posts(%s, %s, %s, %s)",
                                 (user.id, limit, before_c, before_id)))
    rows = merge_top([res["rows"] for res in g.results.values()], newest_key, limit)
    has_more = len(rows) == limit
    return {"items": [card(x) for x in rows],
            "total": sum(res["total"] for res in g.results.values()),
            "next_cursor": encode_cursor(rows[-1]) if has_more else None,
            **g.meta()}


@app.get("/api/messages/{post_id}")
def get_message(post_id: uuid.UUID, user: CurrentUser = Depends(current_user)):
    shard, _ = locate_post(post_id)
    return post_card_on(shard, post_id, user.id)


@app.patch("/api/messages/{post_id}")
def edit(post_id: uuid.UUID, p: PostIn, user: CurrentUser = Depends(current_user)):
    # Author-only: the author's posts are on the author's shard. Feed pages read
    # the body from here (see /api/feed), so no copy goes stale.
    body = p.body.strip()
    tags = sorted({t.lower() for t in TAG_RE.findall(body)})[:10]
    with get_router().conn(user.shard) as c, c.transaction():
        row = c.execute(
            "update m6.posts set body = %s, updated_at = now() where id = %s and author_id = %s "
            "returning id", (body, post_id, user.id)).fetchone()
        if row is None:
            raise HTTPException(404, "Post not found or not yours")
        c.execute("delete from m6.post_tags where post_id = %s", (post_id,))
        c.execute("insert into m6.post_tags (author_id, post_id, tag) select %s, %s, t from unnest(%s::text[]) t",
                  (user.id, post_id, tags))
        c.execute("update m6.feed_items set preview = left(%s, 80) where post_id = %s", (body, post_id))
    return post_card_on(user.shard, post_id, user.id)


@app.post("/api/messages/{post_id}/like")
def like(post_id: uuid.UUID, p: LikeIn | None = Body(None), user: CurrentUser = Depends(current_user)):
    hint = p.author_id if p else None
    shard, author = locate_post(post_id, hint) if hint is None else (get_router().shard_for(hint), hint)
    with get_router().conn(shard) as c:  # likes live with the post
        try:
            c.execute(
                "insert into m6.likes (author_id, post_id, liker_id) values (%s,%s,%s) "
                "on conflict do nothing", (author, post_id, user.id))
        except psycopg.errors.ForeignKeyViolation:
            raise HTTPException(404, "Post not found")
    return {"post_id": post_id, "liked": True}


@app.delete("/api/messages/{post_id}/like")
def unlike(post_id: uuid.UUID, author_id: uuid.UUID | None = None, user: CurrentUser = Depends(current_user)):
    shard, _ = locate_post(post_id, author_id)
    with get_router().conn(shard) as c:
        c.execute("delete from m6.likes where post_id = %s and liker_id = %s", (post_id, user.id))
    return {"post_id": post_id, "liked": False}


# ---------- comments: they live with the post (author's shard) ----------
@app.get("/api/messages/{post_id}/comments")
def list_comments(post_id: uuid.UUID, limit: int = Query(20, ge=1, le=100), cursor: str | None = None,
                  user: CurrentUser = Depends(current_user)):
    """Oldest first (a conversation reads top-down), keyset cursor, total. One shard."""
    shard, _ = locate_post(post_id)
    after_c, after_id = decode_cursor(cursor)
    with get_router().conn(shard) as c:
        rows = c.execute(
            "select id, post_id, commenter_id, commenter_name, body, created_at from m6.comments "
            "where post_id = %s and (%s::timestamptz is null or (created_at, id) > (%s, %s)) "
            "order by created_at, id limit %s", (post_id, after_c, after_c, after_id, limit)).fetchall()
        total = c.execute("select count(*) as n from m6.comments where post_id = %s", (post_id,)).fetchone()["n"]
    items = [{"id": str(r["id"]), "post_id": str(r["post_id"]), "body": r["body"],
              "author": {"id": str(r["commenter_id"]), "display_name": r["commenter_name"]},
              "created_at": r["created_at"].isoformat(), "mine": r["commenter_id"] == user.id} for r in rows]
    return {"items": items, "total": total,
            "next_cursor": encode_cursor(rows[-1]) if len(rows) == limit else None}


@app.post("/api/messages/{post_id}/comments", status_code=201)
def add_comment(post_id: uuid.UUID, p: CommentIn, user: CurrentUser = Depends(current_user)):
    shard, author = locate_post(post_id)
    cid = uuid.uuid4()
    with get_router().conn(shard) as c:
        try:
            row = c.execute(
                "insert into m6.comments (id, author_id, post_id, commenter_id, commenter_name, body) "
                "values (%s, %s, %s, %s, %s, %s) returning created_at",
                (cid, author, post_id, user.id, user.display_name, p.body.strip())).fetchone()
        except psycopg.errors.ForeignKeyViolation:  # post deleted in between
            raise HTTPException(404, "Post not found")
    return {"id": str(cid), "post_id": str(post_id), "body": p.body.strip(),
            "author": {"id": str(user.id), "display_name": user.display_name},
            "created_at": row["created_at"].isoformat(), "mine": True}


@app.delete("/api/messages/{post_id}/comments/{comment_id}")
def delete_comment(post_id: uuid.UUID, comment_id: uuid.UUID, user: CurrentUser = Depends(current_user)):
    """Only the person who wrote the comment can delete it."""
    shard, _ = locate_post(post_id)
    with get_router().conn(shard) as c:
        row = c.execute("delete from m6.comments where id = %s and post_id = %s and commenter_id = %s returning id",
                        (comment_id, post_id, user.id)).fetchone()
    if row is None:
        raise HTTPException(404, "Comment not found or not yours")
    return {"id": str(comment_id), "deleted": True}


@app.get("/api/posts/{author_id}/{post_id}")
def get_post(author_id: uuid.UUID, post_id: uuid.UUID, user: CurrentUser = Depends(current_user)):
    shard = get_router().shard_for(author_id)
    out = post_card_on(shard, post_id, user.id)
    if out["author_id"] != str(author_id):
        raise HTTPException(404, "Post not found")
    out["likes"] = out["like_count"]  # field name used by the M6 smoke test
    return out


@app.get("/api/feed")
def feed(limit: int = Query(50, ge=1, le=100), cursor: str | None = None,
         user: CurrentUser = Depends(current_user)):
    """Home feed: the copies on the reader's shard give the post ids in order (one
    shard); the cards (current body, like count, liked-by-me) come from each
    author's shard in one batched query per shard (keyed scatter)."""
    r = get_router()
    before_c, before_id = decode_cursor(cursor)
    with r.conn(user.shard) as c:  # copies live on the reader's shard
        items = c.execute(
            "select post_id as id, author_id, preview, created_at from m6.feed_items "
            "where owner_id = %s and (%s::timestamptz is null or (created_at, post_id) < (%s, %s)) "
            "order by created_at desc, post_id desc limit %s",
            (user.id, before_c, before_c, before_id, limit)).fetchall()
    ids_by_shard: dict[str, list] = defaultdict(list)
    for it in items:
        ids_by_shard[r.shard_for(it["author_id"])].append(it["id"])

    def cards(s):
        with r.conn(s) as c:
            return c.execute("select * from m6.post_cards(%s, %s)", (ids_by_shard[s], user.id)).fetchall()

    g = scatter(cards, list(ids_by_shard))
    by_id = {row["id"]: row for rows in g.results.values() for row in rows}
    out, missing_names = [], []
    for it in items:
        if it["id"] in by_id:
            out.append(card(by_id[it["id"]]))
        elif r.shard_for(it["author_id"]) in g.failed:  # author's shard down: show the copy
            out.append({**card({**it, "body": it["preview"], "author_name": ""}), "stale": True})
            missing_names.append(it["author_id"])
    if missing_names:
        names = names_for(missing_names)
        for x in out:
            if x.get("stale"):
                x["author"]["display_name"] = names.get(x["author_id"], "")
    return {"items": out, "next_cursor": encode_cursor(items[-1]) if len(items) == limit else None, **g.meta()}


@app.get("/api/search")
def search_posts(
    q: str = Query(min_length=1, max_length=200, description='Words, "a phrase", or, -exclude'),
    sort: Literal["relevance", "newest"] = "relevance",
    page: int = Query(1, ge=1, le=SEARCH_MAX_PAGE),
    tag: str | None = Query(None, pattern=r"^\w{1,40}$"),
    author: uuid.UUID | None = None,
    user: CurrentUser = Depends(current_user),
):
    """Scatter-gather full-text search over every shard's m6.posts.

    Each shard returns its best page*page_size rows, its local total, and its
    hashtag counts. The global top page*page_size is contained in the union of the
    per-shard top page*page_size, so the merged page is exact."""
    if not q.strip():
        raise HTTPException(422, "Query must contain a word")
    r = get_router()
    k = page * SEARCH_PAGE_SIZE
    shards = [r.shard_for(author)] if author else None  # shard pruning
    t0 = time.perf_counter()
    g = scatter(lambda s: run_on(
        s, "select m6.search_posts(%s, %s, %s, %s, null, %s, %s)",
        (q.strip(), user.id, author, tag.lower() if tag else None, sort, k)), shards)
    if not g.results:
        raise HTTPException(503, "Search is unavailable: no shard answered")

    def key(row):
        nk = newest_key(row)
        return nk if sort == "newest" else (-float(row["rank"]), *nk)

    rows = merge_top([res["rows"] for res in g.results.values()], key, SEARCH_PAGE_SIZE,
                     skip=(page - 1) * SEARCH_PAGE_SIZE)
    facet_n: Counter = Counter()
    for res in g.results.values():
        for f in res["facets"]:
            facet_n[f["tag"]] += f["n"]
    facets = sorted(facet_n.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    return {
        "q": q, "sort": sort, "page": page, "page_size": SEARCH_PAGE_SIZE,
        "total": sum(res["total"] for res in g.results.values()),
        "results": [card(x) for x in rows],
        "facets": [{"tag": t, "n": n} for t, n in facets],
        "facets_exact": not g.partial and all(res["facets_complete"] for res in g.results.values()),
        "db_ms": round((time.perf_counter() - t0) * 1000, 1),
        **g.meta(),
    }


# ---------- people ----------
@app.get("/api/users")
def search_people(q: str = Query("", max_length=80), page: int = Query(1, ge=1, le=500),
                  user: CurrentUser = Depends(current_user)):
    """People search on the directory (one indexed query, all users of all shards)."""
    off = (page - 1) * PEOPLE_PAGE_SIZE
    res = run_on(DIRECTORY, "select m6.search_people(%s, %s, %s)", (q.strip(), PEOPLE_PAGE_SIZE, off))
    return {"q": q, "page": page, "page_size": PEOPLE_PAGE_SIZE, "total": res["total"],
            "results": res["rows"], "has_more": off + len(res["rows"]) < res["total"]}


@app.post("/api/follow", status_code=201)
def follow(p: FollowIn, user: CurrentUser = Depends(current_user)):
    if p.user_id == user.id:
        raise HTTPException(400, "You cannot follow yourself")
    r = get_router()
    with r.conn(r.shard_for(p.user_id)) as c:
        if c.execute("select 1 from m6.users where id = %s", (p.user_id,)).fetchone() is None:
            raise HTTPException(404, "User not found")
    payload = {"followee_id": str(p.user_id), "follower_id": str(user.id)}
    with r.conn(user.shard) as c, c.transaction():  # 1 · follower's shard, with its outbox row
        c.execute("insert into m6.following (follower_id, followee_id) values (%s,%s) on conflict do nothing",
                  (user.id, p.user_id))
        oid = c.execute("insert into m6.outbox (kind, payload) values ('follow', %s) returning id",
                        (Jsonb(payload),)).fetchone()["id"]
    delivered = outbox.deliver_now(user.shard, oid, "follow", payload)  # 2 · followee's shard
    return {"follower": user.id, "followee": p.user_id, "delivered": delivered}


@app.delete("/api/follow/{user_id}")
def unfollow(user_id: uuid.UUID, user: CurrentUser = Depends(current_user)):
    payload = {"followee_id": str(user_id), "follower_id": str(user.id)}
    with get_router().conn(user.shard) as c, c.transaction():
        c.execute("delete from m6.following where follower_id = %s and followee_id = %s", (user.id, user_id))
        c.execute("delete from m6.feed_items where owner_id = %s and author_id = %s", (user.id, user_id))
        oid = c.execute("insert into m6.outbox (kind, payload) values ('unfollow', %s) returning id",
                        (Jsonb(payload),)).fetchone()["id"]
    delivered = outbox.deliver_now(user.shard, oid, "unfollow", payload)
    return {"follower": user.id, "followee": user_id, "following": False, "delivered": delivered}


@app.get("/api/following")
def following(user: CurrentUser = Depends(current_user)):
    with get_router().conn(user.shard) as c:
        ids = [r["followee_id"] for r in c.execute(
            "select followee_id from m6.following where follower_id = %s order by created_at desc",
            (user.id,)).fetchall()]
    names = names_for(ids)
    return [{"id": str(i), "followee_id": str(i), "display_name": names.get(str(i), "")} for i in ids]


@app.get("/api/users/{author_id}/posts")
def author_posts(author_id: uuid.UUID, limit: int = Query(20, ge=1, le=100),
                 user: CurrentUser = Depends(current_user)):
    with get_router().conn(get_router().shard_for(author_id)) as c:  # one shard
        rows = c.execute(
            "select * from m6.post_cards(array(select id from m6.posts where author_id = %s "
            "order by created_at desc, id desc limit %s), %s) order by created_at desc, id desc",
            (author_id, limit, user.id)).fetchall()
    return [card(x) for x in rows]


@app.get("/api/stats")
def stats(user: CurrentUser = Depends(current_user)):
    """Campus-wide totals = sum of per-shard counts."""
    g = scatter(lambda s: run_on(s, "select jsonb_build_object('users', (select count(*) from m6.users), "
                                    "'posts', (select count(*) from m6.posts), 'likes', (select count(*) from m6.likes))",
                                 ()))
    totals = Counter()
    for v in g.results.values():
        totals.update(v)
    return {"totals": dict(totals), "per_shard": g.results, **g.meta()}

"""M6 after-sharding fixes: scatter-gather search and feeds, people search,
post-id routing, outbox recovery, partial results.

Unit tests always run. Integration tests need two EMPTY, DISPOSABLE Postgres 17
databases (the schema m6 on them is dropped and rebuilt):
  M6_TEST_SHARD_0_URL=postgresql://postgres@127.0.0.1:55430/postgres \
  M6_TEST_SHARD_1_URL=postgresql://postgres@127.0.0.1:55431/postgres pytest tests/test_sharded.py
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from app_sharded.router import new_post_id, post_bucket, shard_bucket
from app_sharded.scatter import merge_top, newest_key

ROOT = Path(__file__).resolve().parents[1]
URL0, URL1 = os.environ.get("M6_TEST_SHARD_0_URL"), os.environ.get("M6_TEST_SHARD_1_URL")
needs_db = pytest.mark.skipif(not (URL0 and URL1), reason="set M6_TEST_SHARD_0_URL and M6_TEST_SHARD_1_URL")
PW = "test-pass-123"


# ---------- unit ----------
def test_new_post_id_carries_author_bucket():
    for _ in range(200):
        author = uuid.uuid4()
        pid = new_post_id(author)
        assert pid.version == 8 and post_bucket(pid) == shard_bucket(author)
    assert post_bucket(uuid.uuid4()) is None  # legacy random ids are looked up instead


def test_merge_top_is_exact_k_way_merge():
    def row(sec, i):
        return {"created_at": datetime.fromtimestamp(sec).astimezone().isoformat(), "id": str(uuid.UUID(int=i))}
    a = [row(100 - 2 * i, i) for i in range(10)]
    b = [row(99 - 2 * i, 100 + i) for i in range(10)]
    merged = merge_top([a, b], newest_key, 5, skip=3)
    everything = sorted(a + b, key=newest_key)
    assert merged == everything[3:8]


# ---------- integration ----------
@pytest.fixture(scope="module")
def sharded(tmp_path_factory):
    if not (URL0 and URL1):
        pytest.skip("no test shards")
    os.environ.update({"SHARD_0_URL": URL0, "SHARD_1_URL": URL1, "ACTIVE_SHARDS": "2",
                       "M6_POOL_MODE": "session", "M6_OUTBOX_WORKER": "0", "M6_AUTH_CACHE_S": "0",
                       "M6_PRIVATE_DIR": str(tmp_path_factory.mktemp("private"))})
    sys.path.insert(0, str(ROOT / "m6"))
    import shardctl  # noqa: PLC0415

    shardctl.setup(2)
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from app_sharded import router as router_mod  # noqa: PLC0415
    from app_sharded.main import app  # noqa: PLC0415

    router_mod.get_router.cache_clear()
    with TestClient(app) as client:
        yield client, shardctl
    router_mod.get_router.cache_clear()


def register(client, name, email=None):
    email = email or f"{name.lower().replace(' ', '.')}.{uuid.uuid4().hex[:6]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW, "display_name": name})
    assert r.status_code == 201, r.text
    d = r.json()
    return {"id": d["user_id"], "shard": d["shard"], "h": {"Authorization": f"Bearer {d['access_token']}"}, "token": d["access_token"]}


@pytest.fixture(scope="module")
def people(sharded):
    """One user on each shard (register until both shards have one)."""
    client, _ = sharded
    by_shard = {}
    i = 0
    while len(by_shard) < 2:
        u = register(client, f"Shard Person {i}")
        by_shard.setdefault(u["shard"], u)
        i += 1
    return by_shard["shard_0"], by_shard["shard_1"]


def post(client, user, body):
    r = client.post("/api/messages", json={"body": body}, headers=user["h"])
    assert r.status_code == 201, r.text
    return r.json()


@needs_db
def test_post_search_gathers_every_shard_with_exact_pages(sharded, people):
    client, _ = sharded
    a, b = people
    ids = {post(client, a if i % 3 else b, f"zebra crossing number {i} #zoo #s{i % 2}")["id"] for i in range(45)}
    seen, totals = [], set()
    for page in (1, 2, 3):
        r = client.get(f"/api/search?q=zebra&sort=newest&page={page}", headers=a["h"])
        assert r.status_code == 200, r.text
        d = r.json()
        totals.add(d["total"])
        assert d["partial"] is False and d["shards_ok"] == ["shard_0", "shard_1"]
        seen += d["results"]
    assert totals == {45}                                   # total = sum of per-shard counts
    assert [x["id"] for x in seen] == list(dict.fromkeys(x["id"] for x in seen))  # no duplicates
    assert {x["id"] for x in seen} == {str(i) for i in ids}  # nothing dropped from either shard
    stamps = [x["created_at"] for x in seen]
    assert stamps == sorted(stamps, reverse=True)           # merged newest-first across shards
    assert {x["author_id"] for x in seen} == {a["id"], b["id"]}


@needs_db
def test_search_relevance_facets_tag_filter_and_author_pruning(sharded, people):
    client, _ = sharded
    a, b = people
    post(client, a, "giraffe giraffe giraffe tall #savanna")
    post(client, b, "a giraffe at the zoo #savanna #zoo")
    post(client, b, "giraffe #savanna")
    d = client.get("/api/search?q=giraffe", headers=a["h"]).json()
    assert d["total"] == 3
    assert d["results"][0]["body"].startswith("giraffe giraffe giraffe")  # highest ts_rank, from shard_0
    facets = {f["tag"]: f["n"] for f in d["facets"]}
    assert facets["savanna"] == 3 and facets["zoo"] == 1 and d["facets_exact"]
    d = client.get("/api/search?q=giraffe&tag=zoo", headers=a["h"]).json()
    assert d["total"] == 1 and d["results"][0]["author_id"] == b["id"]
    d = client.get(f"/api/search?q=giraffe&author={b['id']}", headers=a["h"]).json()
    assert d["total"] == 2 and d["shards_ok"] == [b["shard"]]          # only the author's shard was asked
    # the author's name is part of the search document (weight B), as in M5
    d = client.get("/api/search?q=%22Shard%20Person%22%20giraffe", headers=a["h"]).json()
    assert d["total"] == 3


@needs_db
def test_search_returns_partial_results_when_a_shard_fails(sharded, people, monkeypatch):
    client, _ = sharded
    a, b = people
    post(client, a, "okapi sighting")
    post(client, b, "okapi again")
    import app_sharded.main as m

    real = m.run_on

    def flaky(shard, *args, **kw):
        if shard == "shard_1":
            raise ConnectionError("shard_1 is down")
        return real(shard, *args, **kw)

    monkeypatch.setattr(m, "run_on", flaky)
    r = client.get("/api/search?q=okapi", headers=a["h"])
    assert r.status_code == 200
    d = r.json()
    assert d["partial"] is True and d["shards_failed"] == ["shard_1"] and d["total"] == 1
    assert not d["facets_exact"]


@needs_db
def test_people_search_spans_both_shards_with_pages_and_total(sharded):
    client, _ = sharded
    users = [register(client, f"Pagey Person {i:02d}") for i in range(25)]
    assert {u["shard"] for u in users} == {"shard_0", "shard_1"}
    h = users[0]["h"]
    p1 = client.get("/api/users?q=pagey", headers=h).json()
    p2 = client.get("/api/users?q=pagey&page=2", headers=h).json()
    assert p1["total"] == 25 and len(p1["results"]) == 20 and p1["has_more"]
    assert len(p2["results"]) == 5 and not p2["has_more"]
    names = [x["display_name"] for x in p1["results"] + p2["results"]]
    assert names == sorted(names) and len(set(names)) == 25
    assert client.get("/api/users?q=%25", headers=h).json()["total"] == 0  # LIKE wildcards are literal


@needs_db
def test_global_feed_merges_shards_with_cursor_and_summed_total(sharded, people):
    client, _ = sharded
    a, b = people
    stats = client.get("/api/stats", headers=a["h"]).json()
    first = client.get("/api/messages?limit=7", headers=a["h"]).json()
    assert first["total"] == stats["totals"]["posts"] and first["total"] > 7
    items, cursor = list(first["items"]), first["next_cursor"]
    while cursor:
        d = client.get(f"/api/messages?limit=7&cursor={cursor}", headers=a["h"]).json()
        items += d["items"]
        cursor = d["next_cursor"]
    assert len(items) == first["total"] and len({x["id"] for x in items}) == len(items)
    keys = [(x["created_at"], x["id"]) for x in items]
    assert keys == sorted(keys, reverse=True)
    assert {x["author_id"] for x in items} >= {a["id"], b["id"]}


@needs_db
def test_home_feed_reads_cards_from_author_shard(sharded, people):
    client, _ = sharded
    a, b = people
    assert client.post("/api/follow", json={"user_id": b["id"]}, headers=a["h"]).json()["delivered"]
    p = post(client, b, "original text #feedtest")
    assert p["remote_copies"] == {a["shard"]: 1} and p["copies_delivered"]
    client.patch(f"/api/messages/{p['id']}", json={"body": "edited text #feedtest"}, headers=b["h"])
    # like with the post id only: the id carries the author's bucket
    assert client.post(f"/api/messages/{p['id']}/like", headers=a["h"]).status_code == 200
    item = next(x for x in client.get("/api/feed", headers=a["h"]).json()["items"] if x["id"] == p["id"])
    assert item["body"] == "edited text #feedtest" and item["like_count"] == 1 and item["liked_by_me"]
    assert item["author"]["display_name"].startswith("Shard Person")
    assert client.delete(f"/api/messages/{p['id']}/like", headers=a["h"]).status_code == 200
    assert client.get(f"/api/messages/{p['id']}", headers=a["h"]).json()["like_count"] == 0


@needs_db
def test_legacy_post_id_is_found_on_any_shard(sharded, people):
    client, shardctl = sharded
    a, b = people
    legacy = uuid.uuid4()
    with shardctl.connect(b["shard"]) as c:
        c.execute("insert into m6.posts (id, author_id, author_name, body) values (%s, %s, 'x', 'legacy post')",
                  (legacy, b["id"]))
    assert client.post(f"/api/messages/{legacy}/like", headers=a["h"]).status_code == 200
    assert client.get(f"/api/messages/{legacy}", headers=a["h"]).json()["like_count"] == 1
    assert client.post(f"/api/messages/{uuid.uuid4()}/like", headers=a["h"]).status_code == 404


@needs_db
def test_outbox_delivers_follow_and_fanout_after_failure(sharded, monkeypatch):
    client, shardctl = sharded
    from app_sharded import outbox

    by = {}
    while len(by) < 2:
        u = register(client, "Outbox Person")
        by.setdefault(u["shard"], u)
    a, b = by["shard_0"], by["shard_1"]
    real = outbox._apply
    monkeypatch.setattr(outbox, "_apply", lambda kind, p: (_ for _ in ()).throw(ConnectionError("down")))
    assert client.post("/api/follow", json={"user_id": b["id"]}, headers=a["h"]).json()["delivered"] is False
    with shardctl.connect("shard_1") as c:
        assert c.execute("select count(*) from m6.followers where followee_id=%s", (b["id"],)).fetchone()[0] == 0
    monkeypatch.setattr(outbox, "_apply", real)
    with shardctl.connect("shard_0") as c:  # skip the backoff for the test
        c.execute("update m6.outbox set next_attempt_at = now() where done_at is null")
    assert outbox.drain_all(min_age_s=0)["shard_0"]["delivered"] >= 1
    with shardctl.connect("shard_1") as c:
        assert c.execute("select count(*) from m6.followers where followee_id=%s and follower_id=%s",
                         (b["id"], a["id"])).fetchone()[0] == 1
    # fan-out: B posts while A's shard is "down"; the copy arrives after the drain
    monkeypatch.setattr(outbox, "_apply", lambda kind, p: (_ for _ in ()).throw(ConnectionError("down")))
    p = post(client, b, "fanout after outage")
    assert p["copies_delivered"] is False
    monkeypatch.setattr(outbox, "_apply", real)
    with shardctl.connect("shard_1") as c:
        c.execute("update m6.outbox set next_attempt_at = now() where done_at is null")
    outbox.drain_all(min_age_s=0)
    assert p["id"] in [x["id"] for x in client.get("/api/feed", headers=a["h"]).json()["items"]]
    with shardctl.connect("shard_1") as c:
        assert c.execute("select count(*) from m6.outbox where done_at is null").fetchone()[0] == 0


@needs_db
def test_unfollow_reconcile_and_logout(sharded):
    client, shardctl = sharded
    by = {}
    while len(by) < 2:
        u = register(client, "Edge Person")
        by.setdefault(u["shard"], u)
    a, b = by["shard_0"], by["shard_1"]
    client.post("/api/follow", json={"user_id": b["id"]}, headers=a["h"])
    post(client, b, "before unfollow")
    assert [x["id"] for x in client.get("/api/following", headers=a["h"]).json()] == [b["id"]]
    assert client.get("/api/following", headers=a["h"]).json()[0]["display_name"] == "Edge Person"
    assert client.delete(f"/api/follow/{b['id']}", headers=a["h"]).json()["delivered"]
    assert client.get("/api/feed", headers=a["h"]).json()["items"] == [] or all(
        x["author_id"] != b["id"] for x in client.get("/api/feed", headers=a["h"]).json()["items"])
    with shardctl.connect("shard_1") as c:
        assert c.execute("select count(*) from m6.followers where followee_id=%s", (b["id"],)).fetchone()[0] == 0
    # a lost second write is repaired by the reconciler
    client.post("/api/follow", json={"user_id": b["id"]}, headers=a["h"])
    with shardctl.connect("shard_1") as c:
        c.execute("delete from m6.followers where followee_id=%s", (b["id"],))
    assert shardctl.reconcile(2)["repaired_missing_followers"] >= 1
    with shardctl.connect("shard_1") as c:
        assert c.execute("select count(*) from m6.followers where followee_id=%s", (b["id"],)).fetchone()[0] == 1
    assert client.post("/api/auth/logout", headers=a["h"]).status_code == 200
    assert client.get("/api/me", headers=a["h"]).status_code == 401


@needs_db
def test_page_is_served_by_the_sharded_api(sharded):
    client, _ = sharded
    r = client.get("/")
    assert r.status_code == 200 and "/static/app.js" in r.text
    assert client.get("/static/app.js").status_code == 200


@needs_db
def test_run_on_applies_statement_timeout_in_one_message(sharded):
    import psycopg

    from app_sharded.scatter import run_on

    assert run_on("shard_1", "select %s::int + 1", (41,)) == 42
    with pytest.raises(psycopg.errors.QueryCanceled):
        run_on("shard_0", "select pg_sleep(0.5)", (), timeout_s=0.1)
    assert run_on("shard_0", "select current_setting('statement_timeout')", ()) == "2s"  # SET LOCAL is in force inside the same message


@needs_db
def test_comments_live_with_the_post_and_only_the_writer_deletes(sharded, people):
    client, shardctl = sharded
    a, b = people                       # a on shard_0, b on shard_1
    p = post(client, b, "what do you think? #comments")
    r = client.post(f"/api/messages/{p['id']}/comments", json={"body": "first from A"}, headers=a["h"])
    assert r.status_code == 201 and r.json()["author"]["display_name"].startswith("Shard Person")
    for i in range(4):
        client.post(f"/api/messages/{p['id']}/comments", json={"body": f"reply {i}"}, headers=b["h"])
    with shardctl.connect("shard_1") as c:   # stored on the post's shard, not the commenter's
        assert c.execute("select count(*) from m6.comments where post_id=%s", (p["id"],)).fetchone()[0] == 5
    with shardctl.connect("shard_0") as c:
        assert c.execute("select count(*) from m6.comments where post_id=%s", (p["id"],)).fetchone()[0] == 0
    page1 = client.get(f"/api/messages/{p['id']}/comments?limit=3", headers=a["h"]).json()
    page2 = client.get(f"/api/messages/{p['id']}/comments?limit=3&cursor={page1['next_cursor']}", headers=a["h"]).json()
    bodies = [x["body"] for x in page1["items"] + page2["items"]]
    assert page1["total"] == 5 and bodies == ["first from A", "reply 0", "reply 1", "reply 2", "reply 3"]
    assert page1["items"][0]["mine"] and not page1["items"][1]["mine"]
    # the count travels with the post card (feed, global feed, search)
    assert client.get(f"/api/messages/{p['id']}", headers=a["h"]).json()["comment_count"] == 5
    found = client.get("/api/search?q=think", headers=a["h"]).json()["results"]
    assert next(x for x in found if x["id"] == p["id"])["comment_count"] == 5
    # only the comment's writer can delete it (not other users, not the post's author)
    a_comment = page1["items"][0]["id"]
    assert client.delete(f"/api/messages/{p['id']}/comments/{a_comment}", headers=b["h"]).status_code == 404
    assert client.delete(f"/api/messages/{p['id']}/comments/{a_comment}", headers=a["h"]).status_code == 200
    assert client.get(f"/api/messages/{p['id']}/comments", headers=a["h"]).json()["total"] == 4
    assert client.post(f"/api/messages/{uuid.uuid4()}/comments", json={"body": "x"}, headers=a["h"]).status_code == 404
    assert client.post(f"/api/messages/{p['id']}/comments", json={"body": ""}, headers=a["h"]).status_code == 422
    with shardctl.connect("shard_1") as c:   # deleting a post deletes its conversation
        c.execute("delete from m6.posts where id=%s", (p["id"],))
        assert c.execute("select count(*) from m6.comments where post_id=%s", (p["id"],)).fetchone()[0] == 0

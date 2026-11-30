"""Create a NEW isolated PostgreSQL dataset; never truncate existing tables."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import secrets

from sqlalchemy import text
from sqlalchemy.schema import CreateSchema

from app.database import Base, engine
from app.models import User, Post, Like, Friendship, Session  # registers metadata

SCALES = {
    "small": (100, 1000, 5000),
    "medium": (1000, 10000, 50000),
    "large": (10000, 100000, 500000),
    # 1.42 million business rows including the generated friendships.
    "million": (20000, 200000, 1000000),
}
TABLES = ("users", "posts", "likes", "friendships", "sessions")


def copy_rows(connection, schema, table, columns, rows):
    # All identifiers are internal constants or validated schema names.
    with connection.connection.driver_connection.cursor() as cursor:
        with cursor.copy(f'COPY "{schema}"."{table}" ({",".join(columns)}) FROM STDIN') as copy:
            for row in rows:
                copy.write_row(row)


def seed(scale, schema, out, random_seed=553):
    import re
    if not re.fullmatch(r"m4_[a-z0-9_]+", schema):
        raise ValueError("Only m4_* schemas are allowed")
    if engine.dialect.name != "postgresql":
        raise ValueError("M4 measurements require PostgreSQL")
    out.mkdir(parents=True, exist_ok=False)
    rng = random.Random(random_seed)
    users, posts, likes = SCALES[scale]
    epoch = datetime(2026, 9, 28, tzinfo=timezone.utc)
    token = secrets.token_urlsafe(32)
    from app.auth import password_hash
    synthetic_hash = password_hash.hash(secrets.token_urlsafe(48))
    author_counts = Counter()
    like_counts = Counter()
    # 80% of posts belong to 20% of authors. IDs are time ordered.
    authors = [rng.randint(1, users // 5) if rng.random() < .8 else rng.randint(users // 5 + 1, users) for _ in range(posts)]
    author_counts.update(authors)
    pairs = set()
    # Last 20% of posts have no likes; first 20% receive ~80% of likes.
    while len(pairs) < likes:
        post = rng.randint(1, posts // 5) if rng.random() < .8 else rng.randint(posts // 5 + 1, posts * 4 // 5)
        pairs.add((rng.randint(1, users), post))
    ordered_pairs = sorted(pairs)
    like_counts.update(post for _, post in ordered_pairs)
    friends = set()
    for user in range(1, users + 1):
        for friend in [i if i < user else i + 1 for i in rng.sample(range(1, users), 10)]:
            friends.add((user, friend))
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout = '300s'"))
        size = c.execute(text("SELECT pg_database_size(current_database())")).scalar_one()
        if size > 350 * 1024**2:
            raise RuntimeError("Database exceeds experiment safety budget (350 MiB); inspect space before seeding")
        c.execute(CreateSchema(schema))  # fails if schema exists; no destructive reset
        scoped = c.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(scoped)
        copy_rows(c, schema, 'users', ['id','email','display_name','password_hash','created_at'],
                  ((i, f'm4-user-{i}@example.com', f'M4 User {i:05d}', synthetic_hash, epoch - timedelta(days=180)) for i in range(1,users+1)))
        copy_rows(c, schema, 'posts', ['id','author_id','body','created_at','updated_at'],
                  ((i, authors[i-1], f'M4 synthetic post {i:06d}. ' + 'Campus activity. ' * 12,
                    epoch - timedelta(seconds=(posts-i)*150*86400/posts), epoch) for i in range(1,posts+1)))
        copy_rows(c, schema, 'likes', ['id','user_id','post_id','created_at'],
                  ((i,u,p,epoch) for i,(u,p) in enumerate(ordered_pairs,1)))
        copy_rows(c, schema, 'friendships', ['id','user_id','friend_id','created_at'],
                  ((i,u,f,epoch) for i,(u,f) in enumerate(sorted(friends),1)))
        copy_rows(c, schema, 'sessions', ['id','user_id','token_hash','expires_at','created_at'],
                  [(1,1,hashlib.sha256(token.encode()).hexdigest(),datetime.now(timezone.utc)+timedelta(days=7),epoch)])
        for table in TABLES:
            c.execute(text(f"SELECT setval(pg_get_serial_sequence('{schema}.{table}', 'id'), (SELECT max(id) FROM {schema}.{table}))"))
            c.execute(text(f'ANALYZE "{schema}"."{table}"'))
        counts = {t: c.execute(text(f'SELECT count(*) FROM "{schema}"."{t}"')).scalar_one() for t in TABLES}
        relation_bytes = c.execute(text("SELECT sum(pg_total_relation_size(c.oid)) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema AND c.relkind='r'"),{'schema':schema}).scalar_one()
    private = Path('m4/.private'); private.mkdir(mode=0o700, exist_ok=True)
    token_path = private / f'{schema}.token'
    token_path.touch(mode=0o600, exist_ok=False)
    token_path.write_text(token)
    sample_rng = random.Random(random_seed + 1)
    manifest = {'scale':scale,'schema':schema,'seed':random_seed,'created_utc':datetime.now(timezone.utc).isoformat(),
                'counts':counts,'relation_bytes':int(relation_bytes),'baseline_database_bytes':size,
                'active_author_post_share':sum(author_counts[i] for i in range(1,users//5+1))/posts,
                'popular_post_like_share':sum(like_counts[i] for i in range(1,posts//5+1))/likes,
                'zero_like_posts':posts-len(like_counts),'max_likes':max(like_counts.values()),
                'post_ids':[p for p,_ in like_counts.most_common(5)] + sample_rng.sample(range(1,posts+1),15),
                'user_ids':[1] + sample_rng.sample(range(2,users+1),19),
                'list_before_ids':[posts+1,posts//2,posts//5], 'list_limit':20}
    (out/'dataset.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(manifest),flush=True)
    engine.dispose()
    return manifest


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scale',choices=SCALES,required=True)
    p.add_argument('--schema',required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--seed',type=int,default=553)
    a=p.parse_args(); seed(a.scale,a.schema,a.out,a.seed)

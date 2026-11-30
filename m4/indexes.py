"""Idempotent supplemental index migration, restricted to M4 schemas."""
import argparse
import re
from sqlalchemy import text
from app.database import engine


def migrate(schema):
    if not re.fullmatch(r'm4_[a-z0-9_]+', schema):
        raise ValueError('Only isolated m4_* schemas are allowed')
    with engine.begin() as c:
        c.execute(text("SET LOCAL lock_timeout = '5s'"))
        c.execute(text(f'CREATE INDEX IF NOT EXISTS ix_m4_posts_author_id_id ON "{schema}".posts (author_id, id DESC)'))
        c.execute(text(f'ANALYZE "{schema}".posts'))
    engine.dispose()


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--schema',required=True)
    migrate(p.parse_args().schema)

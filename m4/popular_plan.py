"""Capture the global-aggregation query separately from the indexed-page matrix."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import text
from app.database import engine
from app.m4_api import popular_query


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dataset',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    d=json.loads(a.dataset.read_text());schema=d['schema']
    if not re.fullmatch(r'm4_[a-z0-9_]+',schema):raise ValueError('Invalid schema')
    sql=str(popular_query().compile(dialect=engine.dialect,schema_translate_map={None:schema},
                                   render_schema_translate=True,compile_kwargs={'literal_binds':True}))
    with engine.connect() as c:
        c.execute(text("SET LOCAL statement_timeout='30s'"))
        plans=[c.execute(text('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+sql)).scalar_one() for _ in range(3)]
    a.out.write_text(json.dumps({'sql':sql,'plans':plans},indent=2)+'\n');engine.dispose()


if __name__=='__main__':main()

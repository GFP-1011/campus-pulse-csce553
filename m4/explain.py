"""Record actual SQL, PostgreSQL plans, indexes and before/after index evidence."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import text
from app.database import engine
from app.m4_api import post_query, user_query
from m4.indexes import migrate


def capture(schema, out, dataset):
    if not re.fullmatch(r'm4_[a-z0-9_]+',schema):raise ValueError('Invalid schema')
    statements={'user-one':user_query(user_id=1),'user-list':user_query(),
                'post-one':post_query(post_id=dataset['post_ids'][0]),'post-list':post_query(),
                'stats-one':post_query(post_id=dataset['post_ids'][0],stats=True),'stats-list':post_query(stats=True),
                'author-stats':post_query(author_id=dataset['counts']['users'],stats=True)}
    result={}
    with engine.connect() as c:
        c.execute(text("SET LOCAL statement_timeout='30s'"))
        for name,stmt in statements.items():
            sql=str(stmt.compile(dialect=engine.dialect, schema_translate_map={None:schema},
                                render_schema_translate=True,compile_kwargs={'literal_binds':True}))
            plans=[]
            for _ in range(3):
                plans.append(c.execute(text('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+sql)).scalar_one())
            result[name]={'sql':sql,'plans':plans}
        result['indexes']=[dict(r) for r in c.execute(text('SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname=:schema ORDER BY tablename,indexname'),{'schema':schema}).mappings()]
    out.write_text(json.dumps(result,indent=2)+'\n')
    engine.dispose()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dataset',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--add-index',action='store_true')
    a=p.parse_args();d=json.loads(a.dataset.read_text())
    if a.add_index:migrate(d['schema'])
    capture(d['schema'],a.out,d)

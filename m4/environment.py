"""Capture non-secret experiment metadata."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
from sqlalchemy import text
from app.database import engine
from app.config import get_settings


def capture(out):
    settings=get_settings()
    with engine.connect() as c:
        postgres=c.execute(text('SHOW server_version')).scalar_one()
        size=c.execute(text('SELECT pg_database_size(current_database())')).scalar_one()
    files=sorted(list(Path('app').glob('*.py'))+list(Path('m4').glob('*.py'))+[Path('requirements.txt')])
    commit=subprocess.run(['git','rev-parse','HEAD'],text=True,capture_output=True)
    result={'captured_utc':datetime.now(timezone.utc).isoformat(),'python':platform.python_version(),
            'platform':platform.platform(),'machine':platform.machine(),'logical_cpus':os.cpu_count(),
            'postgres_version':postgres,'database_bytes':size,'schema':settings.database_schema,
            'application_pool_size':settings.database_pool_size,'application_max_overflow':settings.database_max_overflow,
            'baseline_commit':commit.stdout.strip() if commit.returncode==0 else None,
            'packages':{p:importlib.metadata.version(p) for p in ['fastapi','SQLAlchemy','psycopg','uvicorn']},
            'source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    out.write_text(json.dumps(result,indent=2)+'\n');engine.dispose()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    capture(p.parse_args().out)

"""Run an isolated local API against each already-created PostgreSQL dataset."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        '--scales', nargs='+', choices=['small','medium','large','million'],
        default=['large'],
    )
    p.add_argument('--results',type=Path,default=Path('m4/results'))
    p.add_argument('--port',type=int,default=8004)
    p.add_argument('--concurrency',type=int,nargs='+',default=[1])
    p.add_argument('--popular-only',action='store_true')
    p.add_argument('--include-popular',action='store_true')
    p.add_argument('--kinds',nargs='+',choices=['user-one','user-list','post-one','post-list','stats-one','stats-list'],default=['user-list','post-list','stats-list'])
    a=p.parse_args()
    base=f'http://127.0.0.1:{a.port}'
    for scale in a.scales:
        directory=a.results/scale
        dataset=directory/'dataset.json';d=json.loads(dataset.read_text())
        env={**os.environ,'DATABASE_SCHEMA':d['schema'],'DATABASE_POOL_SIZE':'3','DATABASE_MAX_OVERFLOW':'0'}
        private=Path('m4/.private');private.mkdir(mode=0o700,exist_ok=True)
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('127.0.0.1',a.port))
        with (private/f'{scale}-server.log').open('a') as log:
            process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(a.port),'--workers','1'],env=env,stdout=log,stderr=log)
            try:
                ready=False
                for _ in range(60):
                    if process.poll() is not None:raise RuntimeError('API process exited; check private log')
                    try:
                        with urllib.request.urlopen(base+'/ready',timeout=2) as response:
                            ready=response.status==200
                        if ready:break
                    except Exception:time.sleep(1)
                if not ready:raise RuntimeError('API did not become ready')
                subprocess.run([sys.executable,'-m','m4.environment','--out',str(directory/('popular-environment.json' if a.popular_only else 'local-environment.json'))],env=env,check=True)
                common=[sys.executable,'-m','m4.load','--base',base,'--dataset',str(dataset),
                        '--token-file',str(private/(d['schema']+'.token'))]
                if not a.popular_only:
                    subprocess.run(common+['--out',str(directory/'local-http'),
                                           '--concurrency',*[str(c) for c in a.concurrency],'--kinds',*a.kinds],check=True)
                if a.include_popular or a.popular_only:
                    subprocess.run(common+['--out',str(directory/'popular-http'),'--kinds','popular',
                                           '--concurrency','1'],check=True)
                    subprocess.run([sys.executable,'-m','m4.popular_plan','--dataset',str(dataset),
                                    '--out',str(directory/'popular-plan.json')],env=env,check=True)
            finally:
                process.terminate()
                try:process.wait(timeout=15)
                except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=='__main__':main()

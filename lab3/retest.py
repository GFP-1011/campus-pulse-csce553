#!/usr/bin/env python3
"""Retest the authenticated read workload serially on Local, AWS and Render."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TARGETS = [('local', 'http://127.0.0.1:8010'), ('aws', 'http://3.145.34.242'),
           ('render', 'https://campus-pulse-csce553.onrender.com')]


def utc():
    return datetime.now(timezone.utc).isoformat()


def request(base, path, token='', body=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    req = Request(base+path, headers=headers,
                  data=None if body is None else json.dumps(body).encode())
    with urlopen(req, timeout=90) as response:
        raw = response.read()
        return response.status, json.loads(raw), raw


def feed_evidence(base, token):
    status, feed, raw = request(base, '/api/messages', token)
    assert status == 200 and len(feed) == 100, 'Feed must contain 100 messages'
    return {'utc':utc(), 'rows':len(feed), 'bytes':len(raw),
            'sha256':hashlib.sha256(raw).hexdigest(),
            'post_ids_sha256':hashlib.sha256(json.dumps([x['id'] for x in feed]).encode()).hexdigest()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--targets', nargs='+', choices=['local','aws','render'], default=['local','aws'])
    args = p.parse_args(); out = args.out.resolve()
    selected = [(label, base) for label, base in TARGETS if label in args.targets]
    out.mkdir(parents=True, exist_ok=False)
    # Confirm Local uses PostgreSQL and the existing pooler before app startup.
    from app.config import get_settings
    from sqlalchemy.engine import make_url
    u = make_url(get_settings().sqlalchemy_database_url)
    assert u.drivername.startswith('postgresql'), 'Local must use Supabase, not SQLite'
    manifest = {'started_utc':utc(), 'target_order':[label for label, _ in selected],
                'concurrencies':[1,4,8,16,32], 'warmup_s':10,
                'measurement_s':60, 'rest_s':30, 'timeout_s':30,
                'path':'/api/messages', 'python':sys.version, 'platform':platform.platform(),
                'local_logical_cpus':os.cpu_count(),
                'local_database':{'driver':u.drivername,'port':u.port,'pooler':bool(u.host and 'pooler' in u.host)},
                'driver_sha256':hashlib.sha256((ROOT/'m2/m2-tools/load_baseline.py').read_bytes()).hexdigest(),
                'local_app_sha256':{str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest()
                                    for f in sorted((ROOT/'app').rglob('*.py'))}, 'targets':{}}
    release = Path('/tmp/campus-pulse-aws-20260922-deploy.tar.gz')
    if release.exists():
        compared=[]; mismatches=[]
        with tarfile.open(release) as archive:
            for member in archive.getmembers():
                name=member.name.removeprefix('./')
                if member.isfile() and name.startswith('app/') and name.endswith('.py'):
                    compared.append(name)
                    if not (ROOT/name).exists() or archive.extractfile(member).read() != (ROOT/name).read_bytes():
                        mismatches.append(name)
        manifest['local_vs_archived_aws_release']={'compared_files':compared,'mismatches':mismatches,
             'note':'Matches the saved deployment package; live remote source not inspected.'}
    def save():
        (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    save()
    api_log=(out/'local-api.log').open('w')
    api=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1',
                          '--port','8010','--workers','1'],cwd=ROOT,stdout=api_log,stderr=subprocess.STDOUT)
    sampler=None; token=''
    try:
        for _ in range(30):
            if api.poll() is not None:
                raise RuntimeError('Local startup failed; inspect local-api.log')
            try:
                request(TARGETS[0][1],'/ready'); break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError('Local startup timed out')
        sampler=subprocess.Popen([sys.executable,str(ROOT/'m2/monitor_process.py'),str(api.pid),
                         str(out/'local-resources.csv'),'--duration','2400'],cwd=ROOT)
        with tempfile.TemporaryDirectory(prefix='lab3-retest-auth-') as private:
            auth=Path(private)/'state.json'
            # A new classroom-only identity; no posts, edits or likes are generated.
            _, data, _ = request(TARGETS[1][1],'/api/auth/register',body={
                'email':'lab3-retest-'+secrets.token_hex(8)+'@example.com',
                'password':secrets.token_urlsafe(24),'display_name':'Lab3 read retest'})
            token=data['access_token']
            auth.write_text(json.dumps({'token':token})); auth.chmod(0o600)
            for label, base in selected:
                request(base,'/health')
                manifest['targets'][label]={'base':base,'preflight':feed_evidence(base,token)}
                save()
            assert len({v['preflight']['sha256'] for v in manifest['targets'].values()}) == 1, 'Response payloads differ'
            for index,(label,base) in enumerate(selected):
                if index:
                    print('REST 30 seconds between targets',flush=True); time.sleep(30)
                request(base,'/health')
                before=feed_evidence(base,token)
                assert before['sha256'] == manifest['targets'][label]['preflight']['sha256'], 'Feed changed before series'
                print('BEGIN TARGET',label,utc(),flush=True)
                completed=subprocess.run([sys.executable,'-u',str(ROOT/'lab3/run_load.py'),
                      '--base',base,'--label',label+'-read','--state',str(auth),
                      '--out',str(out/label),'--concurrencies','1','4','8','16','32'],cwd=ROOT)
                manifest['targets'][label]['runner_exit_code']=completed.returncode
                manifest['targets'][label]['after']=feed_evidence(base,token)
                manifest['targets'][label]['payload_unchanged']=manifest['targets'][label]['after']['sha256']==before['sha256']
                stop=out/label/'stop.json'
                if stop.exists():manifest['targets'][label]['stop']=json.loads(stop.read_text())
                manifest['targets'][label]['health_after']=request(base,'/health')[0]
                save()
                if completed.returncode:raise RuntimeError('Load runner failed for '+label)
            manifest['finished_utc']=utc(); save()
            print('RETEST COMPLETE',manifest['finished_utc'],flush=True)
    finally:
        if token:
            try:
                request(TARGETS[1][1],'/api/auth/logout',token,body={})
                manifest['test_session_logged_out']=True
            except Exception as error:
                manifest['logout_error_type']=type(error).__name__
        if sampler:
            sampler.terminate(); sampler.wait(timeout=10)
        api.terminate()
        try:api.wait(timeout=15)
        except subprocess.TimeoutExpired:api.kill();api.wait()
        api_log.close(); save()


if __name__ == '__main__':
    main()

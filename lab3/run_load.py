#!/usr/bin/env python3
"""Run the original load driver; keep tokens out of arguments, logs and results."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', required=True)
    p.add_argument('--label', required=True)
    p.add_argument('--path', default='/api/messages')
    p.add_argument('--state', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--concurrencies', type=int, nargs='+', default=[5, 50, 250])
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop('M2_TOKEN', None)
    if args.state:
        env['M2_TOKEN'] = json.loads(args.state.read_text())['token']
    driver = ROOT/'m2/m2-tools/load_baseline.py'
    for index, concurrency in enumerate(args.concurrencies):
        label = f'{args.label}-c{concurrency}'
        # Keep at least the course's 30-second rest between consecutive stages.
        if index:
            print('REST 30 seconds', flush=True)
            time.sleep(30)
        # Require successful recovery before escalating to the next stage.
        probe = Request(args.base.rstrip('/') + '/health')
        with urlopen(probe, timeout=30) as response:
            assert response.status == 200
        cmd = [sys.executable, '-u', str(driver), '--base', args.base,
               '--path', args.path, '--concurrency', str(concurrency),
               '--duration', '60', '--warmup', '10', '--timeout', '30',
               '--label', label, '--out-dir', str(args.out), '--raw']
        if not args.state:
            cmd.append('--no-auth')
        print('START', label, datetime.now(timezone.utc).isoformat(), flush=True)
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        started = time.monotonic()
        with (args.out/f'{label}.log').open('x') as log:
            completed = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        wall = time.monotonic()-started
        with (args.out/'client-resources.jsonl').open('a') as f:
            f.write(json.dumps({'label': label, 'ended_utc': datetime.now(timezone.utc).isoformat(),
                               'wall_s_including_warmup': wall,
                               'client_cpu_seconds': after.ru_utime+after.ru_stime-before.ru_utime-before.ru_stime,
                               'children_max_rss_kib_high_water': after.ru_maxrss,
                               'driver_sha256': hashlib.sha256(driver.read_bytes()).hexdigest(),
                               'exit_code': completed.returncode})+'\n')
        print((args.out/f'{label}.log').read_text(), flush=True)
        if completed.returncode:
            raise SystemExit(completed.returncode)
        with (args.out/'summary.csv').open() as f:
            row=list(csv.DictReader(f))[-1]
        raw=list(csv.DictReader((args.out/f'{label}.requests.csv').open()))
        reasons=[]
        if float(row['error_rate']) > .10:
            reasons.append('error rate > 10%')
        if float(row['p99_ms']) > 5000:
            reasons.append('P99 > 5000 ms')
        if raw and sum(r['status'] in ('429','502','503') for r in raw) > len(raw)/2:
            reasons.append('majority 429/502/503')
        if reasons:
            (args.out/'stop.json').write_text(json.dumps({'label':label,'reasons':reasons,
                'skipped_concurrencies':args.concurrencies[index+1:]},indent=2))
            print('STOP SERIES:', ', '.join(reasons),flush=True)
            break


if __name__ == '__main__':
    main()

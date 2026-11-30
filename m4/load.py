"""Deterministic closed-loop API matrix, with raw samples and stop rules."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import threading
import time
import urllib.error
import urllib.request

KINDS = {'user-one':(1,False), 'user-list':(1,True), 'post-one':(2,False),
         'post-list':(2,True), 'stats-one':(3,False), 'stats-list':(3,True), 'popular':(3,True)}
CORE_KINDS = [k for k in KINDS if k != 'popular']


def paths(kind, dataset):
    prefix='/api/scaling/'
    if kind=='popular': return [prefix+'popular-posts?limit=20']
    if kind=='user-one': return [prefix+f'users/{i}' for i in dataset['user_ids']]
    if kind=='user-list': return [prefix+f'users?limit=20&after={i}' for i in (0,dataset['counts']['users']//2)]
    resource='post-stats' if kind.startswith('stats') else 'posts'
    if kind.endswith('one'): return [prefix+resource+f'/{i}' for i in dataset['post_ids']]
    return [prefix+resource+f'?limit=20&before={i}' for i in dataset['list_before_ids']]


def request(url, token, expected_list, timeout=10):
    start=time.perf_counter(); status=0; size=0; count=0; error=''
    try:
        req=urllib.request.Request(url, headers={'Authorization':'Bearer '+token})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status=response.status; body=response.read(); size=len(body)
        data=json.loads(body)
        if expected_list:
            if not isinstance(data,list) or len(data)!=20:
                raise ValueError('expected exactly 20 results')
            count=len(data)
        else:
            if not isinstance(data,dict) or 'id' not in data: raise ValueError('expected one result')
            count=1
    except urllib.error.HTTPError as e:
        status=e.code; error='HTTPError'; e.close()
    except Exception as e:
        error=type(e).__name__
    return (time.perf_counter()-start)*1000, status, size, count, error


def percentile(values,p):
    values=sorted(values); position=(len(values)-1)*p/100
    low=int(position); high=min(low+1,len(values)-1)
    return values[low]+(values[high]-values[low])*(position-low)


def stage(base, token, urls, kind, concurrency, seconds):
    barrier=threading.Barrier(concurrency+1); timing={}
    def worker(worker_id):
        rng=random.Random(553+worker_id); samples=[]; barrier.wait()
        while time.perf_counter()<timing['deadline']:
            path=urls[rng.randrange(len(urls))]
            stamp=datetime.now(timezone.utc).isoformat()
            result=request(base+path,token,KINDS[kind][1])
            samples.append((stamp,worker_id,path,*result))
        return samples
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures=[pool.submit(worker,i) for i in range(concurrency)]
        start=time.perf_counter(); timing['deadline']=start+seconds; barrier.wait()
        rows=[row for future in futures for row in future.result()]
    elapsed=time.perf_counter()-start
    rows.sort(key=lambda row:row[0])
    return rows,elapsed


def measure(base, token, dataset, kind, concurrency, out, warmup=10, duration=60, suffix=''):
    label=f'{dataset["scale"]}-{kind}-c{concurrency}{suffix}'
    raw_path=out/(label+'.requests.csv')
    if raw_path.exists(): raise FileExistsError(raw_path)
    urls=paths(kind,dataset)
    for path in urls:
        result=request(base+path,token,KINDS[kind][1])
        if result[1]!=200 or result[-1]:
            failure = {
                'label': label,
                'phase': 'preflight',
                'path': path,
                'latency_ms': result[0],
                'status': result[1],
                'error': result[-1],
            }
            (out/(label+'.preflight.json')).write_text(json.dumps(failure, indent=2)+'\n')
            raise RuntimeError(
                f'Preflight failed: {path} status={result[1]} error={result[-1]}'
            )
    if warmup: stage(base,token,urls,kind,concurrency,warmup)
    start=datetime.now(timezone.utc).isoformat()
    rows,elapsed=stage(base,token,urls,kind,concurrency,duration)
    with raw_path.open('x') as f:
        w=csv.writer(f);w.writerow(['utc','worker','path','latency_ms','status','response_bytes','result_count','error']);w.writerows(rows)
    latencies=[r[3] for r in rows]; success=sum(r[4]==200 and not r[7] for r in rows)
    summary={'label':label,'scale':dataset['scale'],'schema':dataset['schema'],'kind':kind,
             'tables':KINDS[kind][0],'result_count':20 if KINDS[kind][1] else 1,'concurrency':concurrency,
             'start_utc':start,'duration_s':elapsed,'warmup_s':warmup,'measurement_target_s':duration,
             'attempts':len(rows),'successes':success,'rps_success':success/elapsed,
             'mean_ms':sum(latencies)/len(rows),'p50_ms':percentile(latencies,50),
             'p95_ms':percentile(latencies,95),'p99_ms':percentile(latencies,99),
             'error_rate':1-success/len(rows),'mean_response_bytes':sum(r[5] for r in rows)/len(rows)}
    summary['stop']=summary['error_rate']>.1 or summary['p99_ms']>5000
    (out/(label+'.json')).write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary),flush=True)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',required=True); p.add_argument('--dataset',type=Path,required=True)
    p.add_argument('--token-file',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--concurrency',type=int,nargs='+',default=[1,4,8])
    p.add_argument('--kinds',nargs='+',choices=KINDS,default=CORE_KINDS)
    p.add_argument('--duration',type=float,default=60);p.add_argument('--warmup',type=float,default=10)
    p.add_argument('--recovery',type=float,default=30);p.add_argument('--suffix',default='')
    a=p.parse_args()
    if not 0<a.duration<=60 or not 0<=a.warmup<=10 or a.recovery<0 or any(not 1<=c<=48 for c in a.concurrency):p.error('Invalid load bounds')
    a.out.mkdir(parents=True,exist_ok=True)
    dataset=json.loads(a.dataset.read_text());token=a.token_file.read_text().strip()
    manifest={'base':a.base,'dataset_sha256':hashlib.sha256(a.dataset.read_bytes()).hexdigest(),
              'concurrency':a.concurrency,'kinds':a.kinds,'duration':a.duration,'warmup':a.warmup,'recovery':a.recovery,
              'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'seed':553,
              'created_utc':datetime.now(timezone.utc).isoformat()}
    (a.out/('run'+a.suffix+'.json')).write_text(json.dumps(manifest,indent=2)+'\n')
    for kind in a.kinds:
        for concurrency in a.concurrency:
            summary=measure(a.base.rstrip('/'),token,dataset,kind,concurrency,a.out,a.warmup,a.duration,a.suffix)
            time.sleep(a.recovery)
            if summary['stop']:
                # Stop the whole run; do not continue stressing a failing shared DB.
                raise SystemExit('STOP: error rate >10% or P99 >5s; remaining stages skipped')


if __name__=='__main__':main()

#!/usr/bin/env python3
"""Manage this lab's temporary telemetry through the authenticated AWS CLI."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
INSTANCE = 'i-0890ea882b0d73626'
VOLUME = 'vol-0d2555cd7a839d6e4'
REMOTE = '/var/tmp/lab3-load-20260923'
AWS = str(Path.home()/'.local/bin/aws')


def api(service, operation, params):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json') as f:
        json.dump(params, f); f.flush()
        p = subprocess.run([AWS, service, operation, '--profile', 'lab3', '--region', 'us-east-2',
                            '--no-cli-pager', '--output', 'json', '--cli-input-json', 'file://'+f.name],
                           text=True, capture_output=True, timeout=90)
    if p.returncode:
        raise RuntimeError(p.stderr.strip())
    return json.loads(p.stdout) if p.stdout.strip() else {}


def remote(command, out, label, timeout=120):
    response = api('ssm', 'send-command', {'InstanceIds':[INSTANCE], 'DocumentName':'AWS-RunShellScript',
                   'Comment':'Lab3 '+label, 'Parameters':{'commands':[command], 'executionTimeout':[str(timeout)]}})
    cid = response['Command']['CommandId']
    print('SSM', label, cid, flush=True)
    deadline = time.monotonic()+timeout+60
    while time.monotonic() < deadline:
        time.sleep(3)
        try:
            result = api('ssm', 'get-command-invocation', {'CommandId':cid, 'InstanceId':INSTANCE})
        except RuntimeError as error:
            if 'InvocationDoesNotExist' in str(error):
                continue
            raise
        if result['Status'] in ('Pending','InProgress','Delayed'):
            continue
        (out/(label+'.ssm.json')).write_text(json.dumps(result, indent=2))
        if result['Status'] != 'Success':
            raise RuntimeError(result.get('StandardErrorContent','')+'\n'+result.get('StandardOutputContent',''))
        return result.get('StandardOutputContent','')
    raise TimeoutError(cid)


def metrics(start, end):
    specs = [('cpu_avg','AWS/EC2','CPUUtilization','Average',60),
             ('cpu_max','AWS/EC2','CPUUtilization','Maximum',60),
             ('net_in','AWS/EC2','NetworkIn','Sum',60),
             ('net_out','AWS/EC2','NetworkOut','Sum',60),
             ('credit_balance','AWS/EC2','CPUCreditBalance','Minimum',300),
             ('credit_usage','AWS/EC2','CPUCreditUsage','Sum',300),
             ('disk_read','AWS/EBS','VolumeReadOps','Sum',60),
             ('disk_write','AWS/EBS','VolumeWriteOps','Sum',60)]
    queries=[]
    for ident, ns, name, stat, period in specs:
        dim = {'Name':'VolumeId','Value':VOLUME} if ns=='AWS/EBS' else {'Name':'InstanceId','Value':INSTANCE}
        queries.append({'Id':ident, 'MetricStat':{'Metric':{'Namespace':ns,'MetricName':name,'Dimensions':[dim]},
                        'Period':period,'Stat':stat},'ReturnData':True})
    result = api('cloudwatch','get-metric-data',{'MetricDataQueries':queries,'StartTime':start,
                    'EndTime':end,'ScanBy':'TimestampAscending','MaxDatapoints':10000})
    return {'retrieved_utc':datetime.now(timezone.utc).isoformat(), 'queries':queries, **result}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','metrics','fetch','finish','remote'])
    p.add_argument('--out',type=Path,default=ROOT/'lab3/results/load-20260923')
    p.add_argument('--script',type=Path)
    p.add_argument('--label',default='diagnostics')
    args=p.parse_args(); out=args.out; out.mkdir(parents=True,exist_ok=True)
    state_path=out/'telemetry-state.json'
    if args.action=='prepare':
        assert not state_path.exists(), 'Do not overwrite an existing experiment'
        instance=api('ec2','describe-instances',{'InstanceIds':[INSTANCE]})['Reservations'][0]['Instances'][0]
        state={'start_utc':datetime.now(timezone.utc).isoformat(), 'monitoring_before':instance['Monitoring']['State'],
               'instance_id':INSTANCE,'volume_id':VOLUME,'ip':instance['PublicIpAddress']}
        state_path.write_text(json.dumps(state,indent=2))
        if state['monitoring_before']=='disabled':
            api('ec2','monitor-instances',{'InstanceIds':[INSTANCE]})
        widgets=[]
        for i,(title,namespace,names,stat,dimension,value,period) in enumerate([
            ('EC2 CPU (%)','AWS/EC2',['CPUUtilization'],'Maximum','InstanceId',INSTANCE,60),
            ('EC2 network (bytes / minute)','AWS/EC2',['NetworkIn','NetworkOut'],'Sum','InstanceId',INSTANCE,60),
            ('EBS operations / minute','AWS/EBS',['VolumeReadOps','VolumeWriteOps'],'Sum','VolumeId',VOLUME,60),
            ('CPU credit balance','AWS/EC2',['CPUCreditBalance'],'Minimum','InstanceId',INSTANCE,300)]):
            widgets.append({'type':'metric','x':(i%2)*12,'y':(i//2)*6,'width':12,'height':6,
                'properties':{'title':title,'view':'timeSeries','region':'us-east-2','period':period,'stat':stat,
                    'metrics':[[namespace,name,dimension,value] for name in names]}})
        dashboard={'start':'-PT1H','periodOverride':'inherit','widgets':widgets}
        (out/'dashboard.json').write_text(json.dumps(dashboard,indent=2))
        result=api('cloudwatch','put-dashboard',{'DashboardName':'CampusPulse-Lab3','DashboardBody':json.dumps(dashboard)})
        if result.get('DashboardValidationMessages'):
            raise RuntimeError(str(result))
        source=base64.b64encode((ROOT/'lab3/deploy/sample_os.py').read_bytes()).decode()
        command=f'''set -eu
mkdir -p {REMOTE}
printf '%s' '{source}' | base64 -d > {REMOTE}/sample_os.py
lab3_pid=$(systemctl show campus-pulse -p MainPID --value)
lab3_iface=$(ip -o route show default | awk '{{print $5; exit}}')
test "$lab3_pid" -gt 0
systemd-run --unit=lab3-os-sampler --collect --property=RuntimeMaxSec=1800 /usr/bin/python3 {REMOTE}/sample_os.py --pid "$lab3_pid" --interface "$lab3_iface" --seconds 1800 --out {REMOTE}/os.jsonl
systemd-run --unit=lab3-htop --collect --property=RuntimeMaxSec=1800 /bin/sh -c "script -q -c 'stty rows 32 cols 140; TERM=xterm-256color htop -d 10 -p $lab3_pid' --log-timing {REMOTE}/htop.timing {REMOTE}/htop.ansi >/dev/null 2>&1"
systemd-run --unit=lab3-nload --collect --property=RuntimeMaxSec=1800 --setenv=HOME=/root /bin/sh -c "script -q -c 'stty rows 32 cols 140; TERM=xterm-256color nload -t 1000 -u B -U M $lab3_iface' --log-timing {REMOTE}/nload.timing {REMOTE}/nload.ansi >/dev/null 2>&1"
date -u +%Y-%m-%dT%H:%M:%SZ
uname -m
nproc
free -m
htop --version
cd /var/www/myapp
.venv/bin/python - <<'LAB3PY'
import json
from sqlalchemy import text
from app.database import engine
with engine.connect() as c:
    counts={{t:c.execute(text('SELECT count(*) FROM '+t)).scalar() for t in ['users','posts','likes']}}
print(json.dumps({{'pool_size':engine.pool.size(),'max_overflow':engine.pool._max_overflow,'pool_timeout_s':engine.pool._timeout,'counts':counts}}))
LAB3PY
sha256sum /root/lab3-release/app.tar.gz
'''
        print(remote(command,out,'prepare'))
    elif args.action=='metrics':
        state=json.loads(state_path.read_text())
        start=(datetime.fromisoformat(state['start_utc'])-timedelta(minutes=5)).isoformat()
        result=metrics(start,datetime.now(timezone.utc).isoformat())
        stamp=datetime.now(timezone.utc).strftime('%H%M%S')
        (out/f'cloudwatch-{stamp}.json').write_text(json.dumps(result,indent=2))
        (out/'cloudwatch.json').write_text(json.dumps(result,indent=2))
        print({m['Id']:len(m['Values']) for m in result['MetricDataResults']})
    elif args.action=='remote':
        print(remote(args.script.read_text(),out,args.label))
    elif args.action=='fetch':
        command=f'''set -eu
systemctl stop lab3-os-sampler lab3-htop lab3-nload || true
tar -czf {REMOTE}/telemetry.tar.gz -C {REMOTE} os.jsonl htop.ansi htop.timing nload.ansi nload.timing
stat -c %s {REMOTE}/telemetry.tar.gz
'''
        length=int(remote(command,out,'telemetry-size').strip().splitlines()[-1])
        payload=bytearray()
        for i,offset in enumerate(range(0,length,12000)):
            cmd=f"dd if={REMOTE}/telemetry.tar.gz bs=1 skip={offset} count=12000 status=none | base64 -w0"
            payload.extend(base64.b64decode(remote(cmd,out,f'telemetry-chunk-{i}').strip()))
        (out/'telemetry.tar.gz').write_bytes(payload)
        import tarfile
        with tarfile.open(out/'telemetry.tar.gz') as archive:
            archive.extractall(out/'os',filter='data')
        print('Retrieved',len(payload),'bytes')
    elif args.action=='finish':
        state=json.loads(state_path.read_text())
        if state['monitoring_before']=='disabled':
            api('ec2','unmonitor-instances',{'InstanceIds':[INSTANCE]})
        state['monitoring_restored_utc']=datetime.now(timezone.utc).isoformat()
        state_path.write_text(json.dumps(state,indent=2))
        print('Original monitoring restored; EC2 remains running.')


if __name__=='__main__':
    main()

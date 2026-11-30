#!/usr/bin/env python3
"""Calculate report tables and export figures from saved experimental evidence."""
import argparse
import codecs
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates


def dt(s):
    return datetime.fromisoformat(s.replace('Z','+00:00'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=Path('lab3/results/load-20260923'))
    args=p.parse_args(); out=args.out
    rows=[]
    for f in sorted(out.glob('*/summary.csv')):
        for row in csv.DictReader(f.open()):
            for key in ['concurrency','attempts','successes','errors']:
                row[key]=int(row[key])
            for key in ['mean_ms','duration_s','rps_success','p50_ms','p95_ms','p99_ms','max_ms','error_rate']:
                row[key]=float(row[key])
            raw=list(csv.DictReader((f.parent/(row['label']+'.requests.csv')).open()))
            assert len(raw)==row['attempts']
            row['exact_error_pct']=100*row['errors']/row['attempts']
            row['statuses']={code:sum(x['status']==code for x in raw) for code in sorted({x['status'] for x in raw})}
            rows.append(row)
    osrows=[json.loads(s) for s in (out/'os/os.jsonl').read_text().splitlines()]
    cw=json.loads((out/'cloudwatch.json').read_text())
    cloud={r['Id']:list(zip(r['Timestamps'],r['Values'])) for r in cw['MetricDataResults']}
    result=[]
    for row in rows:
        start,end=dt(row['started_utc']),dt(row['ended_utc'])
        if row['label'].startswith('aws-read-'):
            samples=[s for s in osrows if start<=dt(s['utc'])<=end]
            assert samples, 'Missing OS telemetry for '+row['label']
            row['os_samples']=len(samples)
            for key in ['host_cpu_pct','memory_used_mib','uvicorn_cpu_pct_one_core','uvicorn_rss_mib',
                        'uvicorn_threads','network_in_Bps','network_out_Bps','disk_read_ops_s','disk_write_ops_s']:
                row[key+'_max']=max(s[key] for s in samples)
                row[key+'_mean']=sum(s[key] for s in samples)/len(samples)
            row['per_core_cpu_pct_max']=[max(s['per_core_cpu_pct'][i] for s in samples) for i in range(2)]
            row['memory_total_mib']=samples[0]['memory_total_mib']
            lower=start.replace(second=0,microsecond=0)
            row['cloudwatch_bucket_start']=lower.isoformat()
            for key in ['cpu_avg','cpu_max','net_in','net_out','disk_read','disk_write']:
                points=[(t,v) for t,v in cloud[key] if lower<=dt(t)<end]
                row['cw_'+key+'_points']=points
                row['cw_'+key+'_max']=max((v for _,v in points),default=None)
        result.append(row)
    (out/'analysis.json').write_text(json.dumps(result,indent=2))
    fig,axes=plt.subplots(1,3,figsize=(13,4))
    for prefix,label in [('aws-read','AWS authenticated reads'),('render-read','Render authenticated reads'),('aws-health','AWS health control')]:
        selected=sorted([r for r in rows if r['label'].startswith(prefix)],key=lambda r:r['concurrency'])
        if not selected: continue
        for ax,key in zip(axes,['rps_success','p99_ms','exact_error_pct']):
            ax.plot([r['concurrency'] for r in selected],[r[key] for r in selected],marker='o',label=label)
    for ax,ylabel in zip(axes,['Successful requests/s','P99 latency (ms)','Errors (%)']):
        ax.set(xlabel='Concurrent clients',ylabel=ylabel,xticks=[5,50,250]);ax.grid(alpha=.25)
    axes[0].legend(fontsize=7);fig.tight_layout();fig.savefig(out/'performance.png',dpi=170);plt.close(fig)
    fig,axes=plt.subplots(3,1,figsize=(12,9),sharex=True)
    times=[dt(s['utc']) for s in osrows]
    axes[0].plot(times,[s['host_cpu_pct'] for s in osrows],label='OS host CPU, 1s (%)',linewidth=.7)
    axes[0].plot(times,[s['uvicorn_cpu_pct_one_core']/2 for s in osrows],label='Uvicorn CPU / 2 cores (%)',linewidth=.7)
    points=cloud['cpu_avg'];axes[0].plot([dt(t) for t,v in points],[v for t,v in points],'o-',label='CloudWatch CPU, 60s average',linewidth=1)
    axes[0].set_ylabel('CPU (%)');axes[0].legend(fontsize=8)
    axes[1].plot(times,[s['memory_used_mib'] for s in osrows],label='Host MemTotal - MemAvailable')
    axes[1].plot(times,[s['uvicorn_rss_mib'] for s in osrows],label='Uvicorn RSS')
    axes[1].set_ylabel('Memory (MiB)');axes[1].legend(fontsize=8)
    axes[2].plot(times,[s['network_in_Bps']/1024 for s in osrows],label='OS RX')
    axes[2].plot(times,[s['network_out_Bps']/1024 for s in osrows],label='OS TX')
    axes[2].set_ylabel('Traffic (KiB/s)');axes[2].legend(fontsize=8)
    for ax in axes:
        for r in rows:
            if r['label'].startswith('aws-'):
                ax.axvspan(dt(r['started_utc']),dt(r['ended_utc']),alpha=.12,color='orange' if '-read-' in r['label'] else 'green')
        ax.grid(alpha=.2)
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S',tz=times[0].tzinfo))
    axes[-1].set_xlabel('UTC; orange = authenticated read measurement, green = health control')
    fig.tight_layout();fig.savefig(out/'resources.png',dpi=170);plt.close(fig)
    fig,axes=plt.subplots(3,1,figsize=(11,8),sharex=True)
    for key,label in [('net_in','NetworkIn / 60'),('net_out','NetworkOut / 60')]:
        axes[0].plot([dt(t) for t,v in cloud[key]],[v/60/1024 for t,v in cloud[key]],'o-',label=label)
    for key,label in [('disk_read','VolumeReadOps / 60'),('disk_write','VolumeWriteOps / 60')]:
        axes[1].plot([dt(t) for t,v in cloud[key]],[v/60 for t,v in cloud[key]],'o-',label=label)
    axes[2].plot([dt(t) for t,v in cloud['credit_balance']],[v for t,v in cloud['credit_balance']],'o-',label='CPUCreditBalance (5-minute minimum)')
    for ax,ylabel in zip(axes,['KiB/s (minute average)','Operations/s (minute average)','CPU credits']):
        ax.set_ylabel(ylabel);ax.grid(alpha=.2);ax.legend(fontsize=8)
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%H:%M',tz=times[0].tzinfo));axes[-1].set_xlabel('UTC')
    fig.tight_layout();fig.savefig(out/'cloudwatch.png',dpi=170);plt.close(fig)
    # Render actual recorded terminal output; never synthesize terminal metrics.
    import pyte
    from PIL import Image, ImageDraw, ImageFont
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',13)
    terminal_peaks={r['label']:{'htop_core_cpu_pct':0.0,'htop_ram_mib':0.0,'nload_in_Bps':None} for r in rows if r['label'].startswith('aws-read-')}
    for tool in ['htop','nload']:
        content=(out/f'os/{tool}.ansi').read_bytes()
        header,payload=content.split(b'\n',1)
        match=re.search(rb'Script started on (.+?) \[',header)
        began=dt(match.group(1).decode())
        screen=pyte.Screen(140,32);stream=pyte.Stream(screen);decoder=codecs.getincrementaldecoder('utf8')(errors='replace')
        targets={r['label']:dt(r['started_utc'])+(dt(r['ended_utc'])-dt(r['started_utc']))*.75 for r in rows if r['label'].startswith('aws-read')}
        offset=0;elapsed=0
        for line in (out/f'os/{tool}.timing').read_text().splitlines():
            # Stopping the recorder can leave its final timing line incomplete.
            if len(line.split()) != 2:
                continue
            delay,nbytes=line.split();elapsed+=float(delay);nbytes=int(nbytes)
            stream.feed(decoder.decode(payload[offset:offset+nbytes]));offset+=nbytes
            current=began+timedelta(seconds=elapsed)
            if tool=='htop':
                display=screen.display
                cpu_values=[]
                for core in (1,2):
                    match=re.search(r'(\d+(?:\.\d+)?)%',display[core])
                    if match: cpu_values.append(float(match.group(1)))
                match=re.search(r'(\d+(?:\.\d+)?)([KMG])/(\d+(?:\.\d+)?)([KMG])',display[3])
                scale={'K':1/1024,'M':1,'G':1024}
                for label in terminal_peaks:
                    row=next(r for r in rows if r['label']==label)
                    if dt(row['started_utc'])<=current<=dt(row['ended_utc']):
                        if len(cpu_values)==2:
                            terminal_peaks[label]['htop_core_cpu_pct']=max(terminal_peaks[label]['htop_core_cpu_pct'],*cpu_values)
                        if match:
                            terminal_peaks[label]['htop_ram_mib']=max(terminal_peaks[label]['htop_ram_mib'],float(match.group(1))*scale[match.group(2)])
            elif tool=='nload':
                match=re.search(r'Curr:\s*([\d.]+) Byte/s',' '.join(screen.display[2:18]))
                if match:
                    for label in terminal_peaks:
                        row=next(r for r in rows if r['label']==label)
                        if dt(row['started_utc'])<=current<=dt(row['ended_utc']):
                            old=terminal_peaks[label]['nload_in_Bps']
                            terminal_peaks[label]['nload_in_Bps']=max(old or 0,float(match.group(1)))
            for label,target in list(targets.items()):
                if current>=target and target>=began:
                    lines=screen.display
                    (out/f'{tool}-{label}.txt').write_text('\n'.join(lines))
                    image=Image.new('RGB',(1140,600),'#101820');draw=ImageDraw.Draw(image)
                    draw.text((10,8),f'{tool} recorded terminal | {label} | {current.isoformat()}',font=font,fill='#f3ba57')
                    for y,text in enumerate(lines):draw.text((10,35+y*17),text,font=font,fill='#d9e6df')
                    image.save(out/f'{tool}-{label}.png');del targets[label]
    for row in result:
        if row['label'] in terminal_peaks:
            row.update(terminal_peaks[row['label']])
    (out/'analysis.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()

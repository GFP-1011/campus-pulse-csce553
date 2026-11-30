#!/usr/bin/env python3
"""Read Linux kernel counters every second; no credentials or process arguments."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time


def snapshot(pid, interface):
    cpu = {}
    for line in Path('/proc/stat').read_text().splitlines():
        words = line.split()
        if words and words[0].startswith('cpu'):
            cpu[words[0]] = list(map(int, words[1:9]))
    mem = {k: int(v.split()[0]) for k, v in
           (line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())}
    net = [line.split(':', 1)[1].split() for line in
           Path('/proc/net/dev').read_text().splitlines() if line.split(':')[0].strip() == interface][0]
    proc = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    disk = {}
    for line in Path('/proc/diskstats').read_text().splitlines():
        w = line.split()
        if Path('/sys/block', w[2]).exists() and not w[2].startswith(('loop', 'ram')):
            disk[w[2]] = {'reads': int(w[3]), 'writes': int(w[7])}
    return {'monotonic': time.monotonic(), 'utc': datetime.now(timezone.utc).isoformat(),
            'cpu': cpu, 'memory_total_kib': mem['MemTotal'],
            'memory_used_kib': mem['MemTotal'] - mem['MemAvailable'],
            'rx': int(net[0]), 'tx': int(net[8]), 'disk': disk,
            'process_ticks': int(proc[11]) + int(proc[12]),
            'process_rss_kib': int(proc[21]) * os.sysconf('SC_PAGE_SIZE') / 1024,
            'threads': int(proc[17])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pid', type=int, required=True)
    p.add_argument('--interface', required=True)
    p.add_argument('--seconds', type=int, default=1800)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    previous = snapshot(args.pid, args.interface)
    with args.out.open('x', buffering=1) as out:
        for _ in range(args.seconds):
            time.sleep(1)
            now = snapshot(args.pid, args.interface)
            elapsed = now['monotonic'] - previous['monotonic']
            def cpu_percent(key):
                delta = [x-y for x, y in zip(now['cpu'][key], previous['cpu'][key])]
                total = sum(delta)
                return 100 * (total - delta[3] - delta[4]) / total if total else 0
            row = {'utc': now['utc'], 'interval_s': elapsed,
                   'host_cpu_pct': cpu_percent('cpu'),
                   'per_core_cpu_pct': [cpu_percent(k) for k in sorted(now['cpu']) if k != 'cpu'],
                   'memory_used_mib': now['memory_used_kib']/1024,
                   'memory_total_mib': now['memory_total_kib']/1024,
                   'uvicorn_cpu_pct_one_core': 100*(now['process_ticks']-previous['process_ticks']) / os.sysconf('SC_CLK_TCK') / elapsed,
                   'uvicorn_rss_mib': now['process_rss_kib']/1024,
                   'uvicorn_threads': now['threads'],
                   'network_in_Bps': (now['rx']-previous['rx'])/elapsed,
                   'network_out_Bps': (now['tx']-previous['tx'])/elapsed,
                   'disk_read_ops_s': sum(now['disk'][k]['reads']-previous['disk'][k]['reads'] for k in now['disk'])/elapsed,
                   'disk_write_ops_s': sum(now['disk'][k]['writes']-previous['disk'][k]['writes'] for k in now['disk'])/elapsed}
            out.write(json.dumps(row, separators=(',', ':'))+'\n')
            previous = now


if __name__ == '__main__':
    main()

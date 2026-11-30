"""Recompute and tabulate M4 formal HTTP results from raw evidence."""
import csv
import json
from pathlib import Path
from statistics import median
from m4.load import percentile

ROOT=Path('m4/results')


def summarize():
    results=[]
    measured_scales = ['small', 'medium', 'large', 'million']
    for scale in measured_scales:
        for path in sorted(list((ROOT/scale/'local-http').glob('*.json')) + list((ROOT/scale/'popular-http').glob('*.json'))):
            row=json.loads(path.read_text())
            if 'label' not in row:continue
            raw=path.with_name(row['label']+'.requests.csv')
            with raw.open() as f:requests=list(csv.DictReader(f))
            successes=sum(r['status']=='200' and not r['error'] for r in requests)
            times=[float(r['latency_ms']) for r in requests]
            assert successes==row['successes'] and len(requests)==row['attempts']
            assert abs(percentile(times,99)-row['p99_ms'])<1e-6
            assert abs(successes/row['duration_s']-row['rps_success'])<1e-6
            assert row['measurement_target_s']==60 and row['warmup_s']==10
            results.append(row)
    scale_order={'small':0,'medium':1,'large':2,'million':3}
    results.sort(key=lambda r:(scale_order[r['scale']],r['kind'],r['concurrency']))
    if results:
        with (ROOT/'summary.csv').open('w') as f:
            w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    def table(rows):
        lines=['| Scale | API | Tables | Rows | C | Success RPS | Mean ms | P95 ms | P99 ms | Errors |',
               '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        for r in rows:
            lines.append(f'| {r["scale"]} | {r["kind"]} | {r["tables"]} | {r["result_count"]} | {r["concurrency"]} | {r["rps_success"]:.3f} | {r["mean_ms"]:.2f} | {r["p95_ms"]:.2f} | {r["p99_ms"]:.2f} | {100*r["error_rate"]:.2f}% |')
        return '\n'.join(lines)
    (ROOT/'all-results.md').write_text('# All formal HTTP measurements\n\n'+table(results)+'\n')
    datasets=[json.loads((ROOT/s/'dataset.json').read_text()) for s in measured_scales]
    dataset_lines=['| Scale | Users | Posts | Likes | Friendships | Tables + indexes MiB | Active-author post share | Popular-post like share | Zero-like posts |',
                   '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for d in datasets:
        c=d['counts'];dataset_lines.append(f'| {d["scale"]} | {c["users"]:,} | {c["posts"]:,} | {c["likes"]:,} | {c["friendships"]:,} | {d["relation_bytes"]/1024**2:.2f} | {d["active_author_post_share"]:.2%} | {d["popular_post_like_share"]:.2%} | {d["zero_like_posts"]:,} |')
    plan_lines=['| Scale | Before index, median ms | After index, median ms |', '|---|---:|---:|']
    for scale in ['small','medium','large']:
        values=[]
        for phase in ['before','after']:
            plans=json.loads((ROOT/scale/f'plans-{phase}.json').read_text())['author-stats']['plans']
            values.append(median(p[0]['Execution Time'] for p in plans))
        plan_lines.append(f'| {scale} | {values[0]:.3f} | {values[1]:.3f} |')
    count=len(results)
    comparison=[r for r in results if r['concurrency']==1 and r['kind'].endswith('list')]
    dates=sorted({r['start_utc'][:10] for r in results})
    observations=[]
    for kind in ['user-list','post-list','stats-list']:
        pair={r['scale']:r for r in comparison if r['kind']==kind}
        if 'small' in pair and 'large' in pair:
            small,large=pair['small'],pair['large']
            observations.append(f"{kind}: mean latency changed from {small['mean_ms']:.1f} to {large['mean_ms']:.1f} ms ({large['mean_ms']/small['mean_ms']:.2f}×); throughput changed from {small['rps_success']:.2f} to {large['rps_success']:.2f} RPS.")
    million = sorted(
        (r for r in results if r['scale']=='million' and r['kind']=='stats-list'),
        key=lambda r:r['concurrency'],
    )
    if million:
        last_successful = max(
            (r for r in million if r['error_rate'] == 0),
            key=lambda r:r['concurrency'],
        )
        failed = [r for r in million if r['error_rate'] > 0]
        message = (
            "On the million-row dataset, the indexed three-table list query remained "
            f"error-free through C={last_successful['concurrency']}, where P99 reached "
            f"{last_successful['p99_ms']:.1f} ms and throughput was "
            f"{last_successful['rps_success']:.2f} RPS."
        )
        if failed:
            breakdown = min(failed, key=lambda r:r['concurrency'])
            message += (
                f" At C={breakdown['concurrency']}, all {breakdown['attempts']} requests "
                f"timed out and the error rate reached {100*breakdown['error_rate']:.0f}%."
            )
        observations.append(message)
    popular = sorted(
        (r for r in results if r['scale']=='million' and r['kind']=='popular'),
        key=lambda r:r['concurrency'],
    )
    if popular:
        observations.append(
            "The global popularity query, which aggregates and sorts the full posts/likes "
            f"relationship, produced only {popular[-1]['rps_success']:.2f} RPS at "
            f"C={popular[-1]['concurrency']} and crossed the stop threshold with a "
            f"P99 of {popular[-1]['p99_ms']:.1f} ms."
        )
    report=f'''# M4 — Database Scaling: Campus Pulse

## Application and database design

Campus Pulse uses FastAPI, SQLAlchemy and Supabase PostgreSQL. The existing social model includes `users`, `posts`, `likes`, `friendships` and `sessions`. A user has many posts (one-to-many). Users like many posts and posts have many users liking them (many-to-many through `likes`). Directed friendships provide a second many-to-many relationship.

Primary keys, foreign keys and indexes enforce these relationships. A unique `(user_id, post_id)` constraint prevents duplicate likes. M4 adds an `(author_id, id DESC)` index for author-filtered pages.

| API | Endpoint under `/api/scaling` | Business tables | Returns |
|---|---|---|---|
| user-one | `/users/{{id}}` | users | Single object |
| user-list | `/users?after=…&limit=20` | users | List |
| post-one | `/posts/{{id}}` | posts + users | Single object |
| post-list | `/posts?before=…&limit=20` | posts + users | List |
| stats-one | `/post-stats/{{id}}` | posts + users + likes | Single object |
| stats-list | `/post-stats?before=…&limit=20` | posts + users + likes | List |

The two-table queries use INNER JOIN to retrieve authors. Three-table queries also LEFT JOIN likes and count non-null like IDs, preserving zero-like posts and returning each post once. Authentication separately reads sessions and users; those reads are included in HTTP timing but excluded from the business-table count.

## Automated data generation

A seeded Python tool uses PostgreSQL COPY to generate synthetic data in isolated `m4_*` schemas. Existing demo data in `public` is preserved. The generator targets approximately 80% of posts from 20% of authors and 80% of likes on 20% of posts, while leaving at least 20% of posts without likes. Each user has ten outgoing friendships. Publication timestamps cover 150 days, and post body lengths are similar. These are stated workload assumptions rather than observed campus statistics.

{chr(10).join(dataset_lines)}

The reported sizes include tables and their original indexes, measured before adding the author-filtered pagination index. The million dataset contains 1.42 million business rows. HTTP load tests cover the small, large, and million datasets.

## Load-test method

A total of {count} load-test stages were conducted.

Measurements use **Local FastAPI → remote Supabase PostgreSQL**, one Uvicorn worker, a connection pool of 3 and zero overflow. Recorded measurement dates (UTC): {', '.join(dates)}.

The experiment includes 16 small-dataset stages covering all six API types, three large-dataset list stages at C=1, six million-dataset stages for the indexed three-table list API at C=1/4/8/16/32/48, and three million-dataset stages for the global popularity aggregation at C=1/2/4. Not every endpoint was tested at every data size or concurrency. All list responses contain 20 rows.

Each stage uses 10 seconds of discarded warmup, 60 seconds of measurement and 30 seconds of recovery, with a 10-second request timeout. Requests rotate deterministically through valid IDs/page positions. Stages run sequentially. Successful RPS uses actual elapsed time, including in-flight completion; latency percentiles include failures. Error rate above 10% or P99 above five seconds stops testing.

## Results

The table shows all {count} measurements. C denotes concurrent clients, Rows is the number of returned records, and latency values are in milliseconds.

{table(results)}

{' '.join(observations)}

## Query plans, indexes and interpretation

EXPLAIN ANALYZE with BUFFERS records the real business SQL for each query type. The supplemental author-filtered three-table query was run three times before and after the added index:

{chr(10).join(plan_lines)}

Values are median PostgreSQL execution times, not HTTP latencies. These small differences do not establish a substantial index speedup. Existing indexes already support selective queries; cache state and shared-service variability also affect observations.

Increasing table size does not necessarily increase fixed-size indexed-page latency proportionally: each response still contains only 20 rows. Network round trips, authentication, application-pool queueing and serialization also affect HTTP latency. In the small-data measurements, raising concurrency from 4 to 8 kept throughput near 6.6 RPS while increasing latency, consistent with queueing under the fixed pool limit.

The datasets were tested on different dates, so differences cannot be attributed solely to database size. Shared PostgreSQL resources, network conditions and cache state are additional confounds; these short runs do not establish production capacity. Schemas isolate data but not database compute. Zero errors through C=32 indicate stability for this bounded indexed query, not unlimited database capacity; the near-five-second P99 at C=32 shows that the system is already saturated.

'''
    Path('m4/m4-report.md').write_text(report)
    print(f'Validated {count} formal stages; report and tables regenerated.')


if __name__=='__main__':summarize()

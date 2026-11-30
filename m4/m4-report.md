# M4 — Database Scaling: Campus Pulse

## Application and database design

Campus Pulse uses FastAPI, SQLAlchemy and Supabase PostgreSQL. The existing social model includes `users`, `posts`, `likes`, `friendships` and `sessions`. A user has many posts (one-to-many). Users like many posts and posts have many users liking them (many-to-many through `likes`). Directed friendships provide a second many-to-many relationship.

Primary keys, foreign keys and indexes enforce these relationships. A unique `(user_id, post_id)` constraint prevents duplicate likes. M4 adds an `(author_id, id DESC)` index for author-filtered pages.

| API | Endpoint under `/api/scaling` | Business tables | Returns |
|---|---|---|---|
| user-one | `/users/{id}` | users | Single object |
| user-list | `/users?after=…&limit=20` | users | List |
| post-one | `/posts/{id}` | posts + users | Single object |
| post-list | `/posts?before=…&limit=20` | posts + users | List |
| stats-one | `/post-stats/{id}` | posts + users + likes | Single object |
| stats-list | `/post-stats?before=…&limit=20` | posts + users + likes | List |

The two-table queries use INNER JOIN to retrieve authors. Three-table queries also LEFT JOIN likes and count non-null like IDs, preserving zero-like posts and returning each post once. Authentication separately reads sessions and users; those reads are included in HTTP timing but excluded from the business-table count.

## Automated data generation

A seeded Python tool uses PostgreSQL COPY to generate synthetic data in isolated `m4_*` schemas. Existing demo data in `public` is preserved. The generator targets approximately 80% of posts from 20% of authors and 80% of likes on 20% of posts, while leaving at least 20% of posts without likes. Each user has ten outgoing friendships. Publication timestamps cover 150 days, and post body lengths are similar. These are stated workload assumptions rather than observed campus statistics.

| Scale | Users | Posts | Likes | Friendships | Tables + indexes MiB | Active-author post share | Popular-post like share | Zero-like posts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| small | 100 | 1,000 | 5,000 | 1,000 | 1.81 | 77.90% | 78.24% | 283 |
| medium | 1,000 | 10,000 | 50,000 | 10,000 | 11.88 | 79.79% | 79.84% | 3,108 |
| large | 10,000 | 100,000 | 500,000 | 100,000 | 105.68 | 80.09% | 80.03% | 31,358 |
| million | 20,000 | 200,000 | 1,000,000 | 200,000 | 209.23 | 80.09% | 80.00% | 62,687 |

The reported sizes include tables and their original indexes, measured before adding the author-filtered pagination index. The million dataset contains 1.42 million business rows. HTTP load tests cover the small, large, and million datasets.

## Load-test method

A total of 28 load-test stages were conducted.

Measurements use **Local FastAPI → remote Supabase PostgreSQL**, one Uvicorn worker, a connection pool of 3 and zero overflow. Recorded measurement dates (UTC): 2026-09-28, 2026-10-05, 2026-10-14.

The experiment includes 16 small-dataset stages covering all six API types, three large-dataset list stages at C=1, six million-dataset stages for the indexed three-table list API at C=1/4/8/16/32/48, and three million-dataset stages for the global popularity aggregation at C=1/2/4. Not every endpoint was tested at every data size or concurrency. All list responses contain 20 rows.

Each stage uses 10 seconds of discarded warmup, 60 seconds of measurement and 30 seconds of recovery, with a 10-second request timeout. Requests rotate deterministically through valid IDs/page positions. Stages run sequentially. Successful RPS uses actual elapsed time, including in-flight completion; latency percentiles include failures. Error rate above 10% or P99 above five seconds stops testing.

## Results

The table shows all 28 measurements. C denotes concurrent clients, Rows is the number of returned records, and latency values are in milliseconds.

| Scale | API | Tables | Rows | C | Success RPS | Mean ms | P95 ms | P99 ms | Errors |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| small | post-list | 2 | 20 | 1 | 2.635 | 379.43 | 382.99 | 383.48 | 0.00% |
| small | post-list | 2 | 20 | 4 | 6.594 | 603.27 | 848.42 | 887.43 | 0.00% |
| small | post-list | 2 | 20 | 8 | 6.595 | 1202.25 | 1360.02 | 1364.57 | 0.00% |
| small | post-one | 2 | 1 | 1 | 2.639 | 378.95 | 382.25 | 382.93 | 0.00% |
| small | post-one | 2 | 1 | 4 | 6.632 | 601.45 | 872.85 | 898.42 | 0.00% |
| small | post-one | 2 | 1 | 8 | 6.626 | 1196.28 | 1350.62 | 1353.90 | 0.00% |
| small | stats-list | 3 | 20 | 1 | 2.628 | 380.54 | 384.29 | 384.78 | 0.00% |
| small | stats-one | 3 | 1 | 1 | 2.637 | 379.23 | 382.68 | 383.35 | 0.00% |
| small | stats-one | 3 | 1 | 4 | 6.632 | 601.68 | 840.77 | 861.37 | 0.00% |
| small | stats-one | 3 | 1 | 8 | 6.627 | 1198.20 | 1347.60 | 1355.04 | 0.00% |
| small | user-list | 1 | 20 | 1 | 2.637 | 379.11 | 382.52 | 383.06 | 0.00% |
| small | user-list | 1 | 20 | 4 | 6.661 | 598.30 | 833.26 | 846.91 | 0.00% |
| small | user-list | 1 | 20 | 8 | 6.631 | 1198.39 | 1356.95 | 1359.37 | 0.00% |
| small | user-one | 1 | 1 | 1 | 2.637 | 379.12 | 381.94 | 382.23 | 0.00% |
| small | user-one | 1 | 1 | 4 | 6.615 | 601.47 | 824.21 | 828.55 | 0.00% |
| small | user-one | 1 | 1 | 8 | 6.636 | 1195.76 | 1352.78 | 1354.96 | 0.00% |
| large | post-list | 2 | 20 | 1 | 2.402 | 416.36 | 417.78 | 418.66 | 0.00% |
| large | stats-list | 3 | 20 | 1 | 2.394 | 417.61 | 418.90 | 419.72 | 0.00% |
| large | user-list | 1 | 20 | 1 | 2.397 | 417.09 | 420.22 | 430.69 | 0.00% |
| million | popular | 3 | 20 | 1 | 0.508 | 1967.51 | 2477.51 | 2956.48 | 0.00% |
| million | popular | 3 | 20 | 2 | 0.896 | 2230.90 | 2415.50 | 2693.26 | 0.00% |
| million | popular | 3 | 20 | 4 | 1.067 | 3680.55 | 5752.29 | 6277.14 | 0.00% |
| million | stats-list | 3 | 20 | 1 | 2.711 | 368.86 | 371.57 | 372.54 | 0.00% |
| million | stats-list | 3 | 20 | 4 | 6.827 | 583.69 | 808.32 | 860.78 | 0.00% |
| million | stats-list | 3 | 20 | 8 | 6.826 | 1162.51 | 1307.15 | 1311.87 | 0.00% |
| million | stats-list | 3 | 20 | 16 | 6.739 | 2328.25 | 2597.58 | 2638.02 | 0.00% |
| million | stats-list | 3 | 20 | 32 | 6.761 | 4565.18 | 4836.61 | 4838.49 | 0.00% |
| million | stats-list | 3 | 20 | 48 | 0.000 | 10012.09 | 10017.17 | 10019.09 | 100.00% |

user-list: mean latency changed from 379.1 to 417.1 ms (1.10×); throughput changed from 2.64 to 2.40 RPS. post-list: mean latency changed from 379.4 to 416.4 ms (1.10×); throughput changed from 2.64 to 2.40 RPS. stats-list: mean latency changed from 380.5 to 417.6 ms (1.10×); throughput changed from 2.63 to 2.39 RPS. On the million-row dataset, the indexed three-table list query remained error-free through C=32, where P99 reached 4838.5 ms and throughput was 6.76 RPS. At C=48, all 288 requests timed out and the error rate reached 100%. The global popularity query, which aggregates and sorts the full posts/likes relationship, produced only 1.07 RPS at C=4 and crossed the stop threshold with a P99 of 6277.1 ms.

## Query plans, indexes and interpretation

EXPLAIN ANALYZE with BUFFERS records the real business SQL for each query type. The supplemental author-filtered three-table query was run three times before and after the added index:

| Scale | Before index, median ms | After index, median ms |
|---|---:|---:|
| small | 0.174 | 0.160 |
| medium | 0.113 | 0.090 |
| large | 0.097 | 0.096 |

Values are median PostgreSQL execution times, not HTTP latencies. These small differences do not establish a substantial index speedup. Existing indexes already support selective queries; cache state and shared-service variability also affect observations.

Increasing table size does not necessarily increase fixed-size indexed-page latency proportionally: each response still contains only 20 rows. Network round trips, authentication, application-pool queueing and serialization also affect HTTP latency. In the small-data measurements, raising concurrency from 4 to 8 kept throughput near 6.6 RPS while increasing latency, consistent with queueing under the fixed pool limit.

The datasets were tested on different dates, so differences cannot be attributed solely to database size. Shared PostgreSQL resources, network conditions and cache state are additional confounds; these short runs do not establish production capacity. Schemas isolate data but not database compute. Zero errors through C=32 indicate stability for this bounded indexed query, not unlimited database capacity; the near-five-second P99 at C=32 shows that the system is already saturated.


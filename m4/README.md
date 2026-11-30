# M4 — Database Scaling

Campus Pulse extends the existing FastAPI / SQLAlchemy / PostgreSQL application with six explicit business-query shapes. Existing M1–M3 data stays in `public`; M4 uses separate `m4_*` schemas. Schema isolation separates data, not PostgreSQL compute or connection limits.

Main report: [m4-report.md](m4-report.md). Data model and SQL: [design.md](design.md).

## Final measurement scope

The submission contains 28 formal stages. Sixteen small-dataset stages cover all six API shapes, three large-dataset stages compare one-, two-, and three-table lists, six million-dataset stages test the indexed three-table list at C=1/4/8/16/32/48, and three stages test the global popularity aggregation at C=1/2/4. The million dataset contains 1.42 million business rows.

## Reproduce

Run from the repository root with the existing `.venv` and a PostgreSQL `DATABASE_URL` in `.env`. Never commit credentials or `m4/.private/`.

```bash
# Choose a NEW schema and output directory for every new dataset.
.venv/bin/python -m m4.seed --scale small --schema m4_small_new --out m4/results/small-new
.venv/bin/python -m m4.explain --dataset m4/results/small-new/dataset.json --out m4/results/small-new/plans-before.json
.venv/bin/python -m m4.explain --dataset m4/results/small-new/dataset.json --out m4/results/small-new/plans-after.json --add-index

# Run a dedicated application process; the original application defaults to public.
DATABASE_SCHEMA=m4_small_new DATABASE_POOL_SIZE=3 DATABASE_MAX_OVERFLOW=0 \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8004
```

In another terminal:

```bash
.venv/bin/python -m m4.load --base http://127.0.0.1:8004 \
  --dataset m4/results/small-new/dataset.json \
  --token-file m4/.private/m4_small_new.token \
  --out m4/results/small-new/http --concurrency 1
```

For the size comparison, generate a fresh `large` dataset, restart the dedicated application with its matching `DATABASE_SCHEMA`, and add `--kinds user-list post-list stats-list --concurrency 1` to the load command. Run one series at a time. The bearer token is specific to its schema, expires after seven days, and is never written to public evidence. Synthetic users have an unknown random password; only the private experiment token provides access.

The dataset generator refuses existing schemas, never drops or truncates data, and checks a conservative database-space threshold before writing. It creates all tables in a single transaction with PostgreSQL COPY, then advances ID sequences and runs ANALYZE. The additive index migration is idempotent and restricted to M4 schemas.

Each HTTP request has a 10-second timeout. The runner verifies all request paths first, uses fixed per-worker random seeds, discards warmup, records every measured request, and stops the entire series if error rate exceeds 10% or P99 exceeds five seconds. Success requires HTTP 200 and the expected JSON shape/result count. RPS divides successful requests by actual elapsed time, including draining in-flight requests. Latency percentiles include failures. Tokens and authorization headers are omitted from results.

`--duration 1 --warmup 0 --recovery 0 --concurrency 1` is for smoke checks only, never capacity evidence. Formal defaults are 10-second warmup, 60-second measurement, 30-second recovery. A selected three-stage run takes approximately five to six minutes.

The million-row concurrency check uses:

```bash
.venv/bin/python -m m4.load --base http://127.0.0.1:8004 \
  --dataset m4/results/million/dataset.json \
  --token-file m4/.private/m4_million_20261014.token \
  --out m4/results/million/local-http \
  --kinds stats-list --concurrency 1 4 8 16 32 48
```

## Validation

```bash
.venv/bin/python -m pytest -q
```

SQLite tests validate API behavior only; actual schema isolation, PostgreSQL plans, and data scale are checked against PostgreSQL. Lists use 20 results in experiments, with an API maximum of 100.

## References

- [PostgreSQL 17: EXPLAIN](https://www.postgresql.org/docs/17/sql-explain.html): actual execution and buffer evidence.
- [PostgreSQL 17: ANALYZE](https://www.postgresql.org/docs/17/sql-analyze.html): planner statistics after bulk loading.

## Reduced follow-up run

For existing datasets under `m4/results/{small,medium,large}`, with a valid private token and port 8004 free:

```bash
.venv/bin/python -m m4.run_local --scales large --concurrency 1 \
  --kinds user-list post-list stats-list
.venv/bin/python -m m4.summarize
```

This is also the orchestrator's default scope. It starts/stops its own temporary API, captures environment metadata, and runs exactly three stages. It stops on a failed series. Outputs refuse to overwrite existing request files; use a fresh results root with `--results` for another independent run. No cloud deployment is needed for this local experiment. Tokens from the dataset generator expire after seven days; renew the isolated test session before reusing older datasets (renewed sessions follow the configured application session TTL). The recorded follow-up renewed the large-data token without changing business rows.

The optional popularity endpoint and its plan recorder remain available for later experiments, but the orchestrator only measures it when explicitly given `--include-popular` or `--popular-only`. They are not part of the submitted load matrix.

The summarizer verifies counts, RPS and P99 against raw request CSVs before regenerating the report and complete result table. The original small-series source snapshots are preserved under `results/source/`.

# M4 — completed reduced experiment

Completed 2026-10-05. The user approved retaining the 16 existing small-data stages and adding only three large-data C=1 list stages. The final dataset contains **19 formal stages, all with zero request errors**. Do not resume the earlier 54-stage plan or automatically run popularity tests.

## Submission

- `m4-report.md`: final English report with all six API shapes, generated distributions, C=1 size comparison, indexes, and limitations.
- `results/all-results.md` and `results/summary.csv`: all 19 stages; individual request CSVs remain in each `local-http` directory.
- `README.md`: reproduction instructions; `design.md`: ER diagram and query specification.
- `python -m m4.summarize` verifies raw success counts, RPS and P99 and regenerates the report.

## Measured environment

Local FastAPI → remote Supabase PostgreSQL, one worker, pool size 3, zero overflow. Small measurements were recorded September 28 and large follow-up October 5 (UTC); the report explicitly notes that date/network/shared-service differences prevent attributing all latency change to data size. These are not EC2 measurements.

Three isolated schemas remain: `m4_small_20260928`, `m4_medium_20260928`, `m4_large_20260928`. Medium has data and query-plan evidence only. Existing public/demo data was preserved. The large-data follow-up verified 10,000 users, 100,000 posts and 500,000 likes; only its test authentication session was renewed. Tokens remain in ignored `m4/.private/` and must not be printed or committed.

## Validation and scope

The final local suite passed 19 tests. Raw-result validation, document-link checks and private-token exclusion checks passed. Core query functions match the original small-run source snapshot. The optional popularity endpoint is implemented but was not load-tested in this final scope.

The reduced runner starts and stops its own temporary server on port 8004. Its log for this run is `/tmp/m4-final-three.log`. No AWS resource or deployment was changed. Existing EC2 remains outside this narrowed experiment. Preserve all pre-existing M3 changes and the original demo data. No commit or push was performed.

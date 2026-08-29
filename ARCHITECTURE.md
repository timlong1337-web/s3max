# S3X Architecture

## Layers

```
Browser (HTML/CSS/vanilla JS)  ─┐
CLI (argparse)                 ─┤→  routes/ (Flask blueprints)  →  services/  →  aws/ (boto3 wrappers)
                                │                 │                    │
                                │                 └── database/ (SQLite, WAL)
                                └─────────────────── services/jobs.py (thread pool)
```

- **`s3x/aws/`** — thin, per-domain boto3 wrappers. Every call goes through
  `errors.aws_call()` and returns an `AwsResult` (`ok/data/error/unconfigured`),
  so callers never guess whether a failure was a missing permission, a missing
  resource, throttling, or "feature not configured".
- **`s3x/services/`** — all business logic, shared verbatim by web and CLI:
  discovery, inventory, security, policy analysis, encryption analysis,
  lifecycle analysis, cost, checksum, transfer, migration, recovery,
  classification, batch building, benchmarking, reporting, search.
- **`s3x/routes/`** — Flask blueprints. `pages.py` renders template shells;
  `api.py` / `api_objects.py` / `api_ops.py` expose the JSON API the frontend
  consumes.
- **`s3x/database/`** — a versioned-migration SQLite layer (WAL mode,
  per-thread connections) plus typed stores (`JobStore`, `FindingStore`,
  `AuditStore`).
- **`s3x/templates/` + `s3x/static/`** — Jinja templates, a custom CSS design
  system with dark/light themes, `app.js` (runtime: fetch helpers, modals,
  drawers, toasts, command palette, global search, SSE job watching),
  `charts.js` (pure-SVG donut/bar/line/gauge charts), and one JS module per page.

## Error model

`errors.py` classifies every `ClientError` into categories:
`permission`, `not_found`, `unconfigured`, `throttle`, `token`, `state`,
`unsupported`, `network`, `credentials`, `kms`, `other`. Inspection endpoints
treat "not configured" responses (`NoSuchLifecycleConfiguration`, …) as
successful empty results, so the UI shows *Not configured* instead of an error.
`routes/helpers.aws_response()` mirrors the category as an HTTP status
(403/404/401/429/502…), and the frontend renders *Permission Required* /
*Unsupported by this bucket/service* states.

## Background jobs

`services/jobs.py` implements a stdlib-only engine:

- bounded `ThreadPoolExecutor` workers drain a `queue.Queue` of job ids;
- job rows (status, progress, counters, result, events) live in SQLite;
- handlers receive a `JobContext` with `checkpoint()` (cooperative
  cancel/pause), `progress()`, and `event()`;
- on startup, jobs left `running` by a dead process are marked `paused` and can
  be resumed — resumable handlers (transfer/migration) skip already-completed
  items via the `transfer_items` table.

Job kinds are registered in `services/handlers.py`: `discovery`, `inventory`,
`security_scan`, `transfer`, `migration`, `recovery`, `checksum`, `benchmark`,
`mpu_cleanup`.

## Transfer engine

`services/transfer.py`:

- single-request copy under the multipart threshold, `upload_part_copy`
  multipart beyond it (5 GB single-copy AWS limit respected);
- `AdaptiveLimiter` shrinks concurrency on `SlowDown` and grows it back after
  sustained success; retries use exponential backoff with full jitter;
  permanent failures (auth, not-found) are not retried;
- optional `TokenBucket` bandwidth limiting for streamed transfers;
- verification compares whatever strongest evidence both sides share
  (SHA256/CRC64NVME/CRC32C/CRC32 checksums, then plain ETags, then size);
- state is fully persisted: each object is a `transfer_items` row, so a
  paused/killed job resumes exactly where it stopped.

## Inventory

`services/inventory.py` streams paginated listings directly into SQLite in
batches (default 500 rows/insert); nothing beyond one page is held in memory.
Analytics (per-class, age buckets, largest objects, prefixes, version stats)
are computed in SQL over indexed columns, so million-object runs stay fast.
For estates beyond the configured `inventory_max_objects`, AWS-managed
S3 Inventory configurations are surfaced per bucket.

## Scale guardrails

- server-side pagination everywhere (ListObjectsV2 tokens, SQLite LIMIT/OFFSET);
- bounded thread pools for discovery enrichment, transfers, benchmarks;
- adaptive botocore retry mode (`adaptive`) plus app-level jittered backoff;
- the browser never receives unbounded lists — pages fetch windows only.

## Directory map

```
app.py                  # entry point (python app.py)
s3x/
  __init__.py           # create_app() factory
  __main__.py           # python -m s3x
  config.py errors.py logging_setup.py
  aws/                  # session, accounts, buckets, objects, versions, policies,
                        # encryption, lifecycle, replication, access_points,
                        # inventory, batch, glacier, object_lock, notifications, metrics
  services/             # jobs, handlers, discovery, inventory, security,
                        # policy_analysis, encryption_analysis, lifecycle_analysis,
                        # cost_analysis, checksum, transfer, migration, recovery,
                        # classification, batch_builder, benchmarking, reporting, search
  database/             # database.py (WAL sqlite), models.py, migrations.py
  routes/               # pages.py, api.py, api_objects.py, api_ops.py, helpers.py
  templates/            # base.html + one template per page
  static/css/app.css    # design system (dark + light)
  static/js/            # app.js, charts.js, pages/*.js
  cli/cli.py            # argparse CLI
config/pricing.json     # editable cost model (estimates)
tests/                  # pytest suite (mocked AWS)
reports/                # generated report files
```

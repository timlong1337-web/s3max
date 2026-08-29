# S3X Configuration

Configuration precedence (highest wins):

1. `S3X_*` environment variables
2. JSON config file — `config/config.json` by default, or the path in
   `S3X_CONFIG` / `--config`
3. Built-in defaults

Secrets never belong in the config file; credentials flow exclusively through
the boto3 provider chain.

## config/config.json

```json
{
  "default_profile": null,
  "default_region": "us-east-1",
  "max_api_retries": 8,
  "database_path": "data/s3x.db",
  "job_workers": 4,
  "transfer_workers": 8,
  "multipart_threshold_mb": 64,
  "multipart_part_size_mb": 64,
  "max_bandwidth_mbps": 0,
  "transfer_max_retries": 5,
  "inventory_page_size": 1000,
  "inventory_batch_insert": 500,
  "inventory_max_objects": 5000000,
  "page_size": 50,
  "log_level": "INFO",
  "log_file": "",
  "reports_dir": "reports",
  "pricing_path": "config/pricing.json"
}
```

| Key | Meaning |
| --- | --- |
| `default_profile` | AWS profile at startup (`null` = default chain) |
| `default_region` | Region used when a bucket's region is unknown |
| `max_api_retries` | botocore adaptive-retry attempts |
| `database_path` | SQLite file (WAL mode; parent dirs auto-created) |
| `job_workers` | Background job worker threads |
| `transfer_workers` | Max parallel transfer workers (adaptive limiter ceiling) |
| `multipart_threshold_mb` / `multipart_part_size_mb` | Multipart copy tuning |
| `max_bandwidth_mbps` | Token-bucket cap for streamed transfers (0 = unlimited) |
| `transfer_max_retries` | Per-object retries (exponential backoff + jitter) |
| `inventory_*` | Streaming inventory page/batch sizes and hard cap |
| `log_level` / `log_file` | Structured logging destination and level |
| `reports_dir` | Where generated report files are written |
| `pricing_path` | Cost-model JSON (see below) |

## Environment variables

`S3X_CONFIG`, `S3X_PROFILE`, `S3X_REGION`, `S3X_DB_PATH`, `S3X_JOB_WORKERS`,
`S3X_TRANSFER_WORKERS`, `S3X_MULTIPART_THRESHOLD_MB`,
`S3X_MULTIPART_PART_SIZE_MB`, `S3X_MAX_BANDWIDTH_MBPS`, `S3X_LOG_LEVEL`,
`S3X_LOG_FILE`, `S3X_REPORTS_DIR`, `S3X_PRICING_PATH`, `S3X_PAGE_SIZE`.

Standard AWS variables (`AWS_PROFILE`, `AWS_DEFAULT_REGION`,
`AWS_ACCESS_KEY_ID`, …) are honored by boto3 as usual.

## Pricing model (`config/pricing.json`)

Every cost figure in S3X is an **estimate** computed from this editable file —
storage rates per class, request rates, lifecycle transition fees, retrieval
and restore fees per tier, transfer rates, replication rate. Adjust it to your
region/contract; it can also be edited live on the **Settings** page. Prices
are cached and hot-reloaded when the file's mtime changes.

## Profiles & regions

Switch the active AWS profile/region from the top bar (or `--profile/--region`
on the CLI). The choice is persisted in SQLite (`app_settings`), and client
caches are dropped so the switch takes effect without restarting.

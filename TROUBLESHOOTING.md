# Troubleshooting S3X

## "Not connected" / "No credentials" in the sidebar

boto3 found no usable credentials. Fix any of:

- `aws configure` (or `aws configure sso`) and pick the profile in the top bar;
- export `AWS_PROFILE=…` or `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`;
- run on infrastructure with an instance/container role.

`ExpiredToken` / `InvalidClientTokenId` means the current credentials are stale
(common with SSO/temporary creds) — refresh them (`aws sso login`) and press ⟳.

## "Permission Required" on a panel

The audit principal lacks that specific API action. The panel names the
operation (e.g. `s3:GetBucketPolicy`). Read-only S3X operation is roughly
covered by `ReadOnlyAccess` or: `s3:List*`, `s3:GetBucket*`, `s3:GetObject*`,
`s3:GetLifecycleConfiguration`, `s3:GetReplicationConfiguration`,
`s3:GetEncryptionConfiguration`, `sts:GetCallerIdentity`,
`cloudwatch:GetMetricData`, plus `kms:DescribeKey` and `s3:ListAccessPoints`
where used. Everything continues to work partially — denied probes surface as
UNKNOWN instead of failing scans.

## Dashboard shows 0 buckets

The dashboard reads the local discovery cache. Click **Refresh discovery**
(or `python -m s3x buckets discover`) after connecting.

## Objects/Storage columns show "—"

Bucket size/count come from CloudWatch's free daily storage metrics
(`BucketSizeBytes`/`NumberOfObjects`). New buckets have no datapoints for up to
~24h, and the principal needs `cloudwatch:GetMetricData`. Inventory scans give
exact numbers independently.

## SlowDown / throttling during transfers

Expected on very hot prefixes: the engine automatically halves concurrency,
retries with jittered backoff, and recovers. Lower `transfer_workers` or set
`max_bandwidth_mbps` in the config for sustained gentleness.

## Job stuck "paused — Interrupted by application restart"

The process died mid-job. Open Job Center → **Retry/Resume**; transfer and
migration jobs continue from their last completed item.

## "database is locked"

SQLite is in WAL mode with a 30 s busy timeout, so this is rare; it usually
means two S3X processes share one `database_path`. Give each instance its own
DB file (`S3X_DB_PATH`).

## Glacier restore says InvalidObjectState

The object is not in an archive class, or is already restored. Check the
object detail page's Restore field; ongoing restores show
`ongoing-request="true"`.

## Benchmarks fail immediately

The chosen bucket must allow `s3:PutObject`/`s3:GetObject`/`s3:DeleteObject`
for the test prefix `.s3x-benchmark/`. Objects are always cleaned up, even on
failure.

## Where are logs?

Structured logs go to stderr (and `log_file` if configured). Raise verbosity
with `S3X_LOG_LEVEL=DEBUG`. Per-job event logs are in Job Center → View.

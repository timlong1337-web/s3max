# S3X CLI

The CLI drives the exact same service modules as the web dashboard.

```
python -m s3x <command> [subcommand] [options]
```

Global options (accepted by every leaf command): `--profile`, `--region`,
`--config`, `--json`.

## Commands

### Buckets

```bash
python -m s3x buckets list              # live ListBuckets
python -m s3x buckets list --cached     # enriched local cache (fast)
python -m s3x buckets discover          # full discovery + enrichment job
python -m s3x buckets discover --no-metrics
```

### Security

```bash
python -m s3x security scan                       # full-account audit
python -m s3x security findings                   # latest findings table
python -m s3x security findings --severity HIGH --json
```

### Inventory

```bash
python -m s3x inventory scan my-bucket
python -m s3x inventory scan my-bucket --prefix logs/ --versions
python -m s3x inventory runs
```

### Transfer

```bash
python -m s3x transfer --src-bucket a --dst-bucket b --key path/f1 --key path/f2
python -m s3x transfer --src-bucket a --dst-bucket b --key f --dst-key renamed/f --no-verify
```

### Migration

```bash
python -m s3x migration --src-bucket a --dst-bucket b --src-prefix data/ --dry-run
python -m s3x migration --src-bucket a --dst-bucket b --src-prefix data/ \
    --dst-prefix archive/ --regex '\.parquet$' --incremental
```

### Recovery

```bash
python -m s3x recovery plans                       # list plans (build them in the UI)
python -m s3x recovery execute rcp-abc123          # dry-run summary
python -m s3x recovery execute rcp-abc123 --confirm
```

### Checksums

```bash
python -m s3x checksum verify my-bucket path/to/object
python -m s3x checksum verify my-bucket key --version VERSION_ID --max-bytes 1073741824
```

Exit code 0 = verified / no mismatch; 1 = mismatch or error.

### Jobs & server

```bash
python -m s3x jobs list --status failed
python -m s3x serve --host 0.0.0.0 --port 5000
```

Long-running commands show a live progress spinner (stderr) and print the job
result JSON when finished; `--json` switches all output to machine-readable
JSON.

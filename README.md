# S3X — Amazon S3 Management & Operations Platform

S3X is a production-grade, self-hosted S3 management console built entirely with
**Python, Flask, boto3/botocore, Jinja2, SQLite, and vanilla HTML/CSS/JavaScript** —
no frontend frameworks, no external services, no build system.

It gives AWS administrators a professional browser dashboard (plus a full CLI) for:

- **Discovery** — enumerate and enrich every bucket (region, versioning, encryption,
  Block Public Access, Object Lock, replication, lifecycle, logging, tags, storage
  metrics from CloudWatch) with per-bucket risk scoring
- **Object operations** — folder-style browser with server-side pagination, filters
  (prefix/regex/wildcard/size/date/storage class), upload, download (presigned),
  copy, move, delete, restore, storage-class changes, tag & metadata editing
- **Version history** — visual timelines per key, restore-as-current, undelete
  (delete-marker removal), permanent version deletes, version comparison
- **Security Center** — full-account audits of BPA, policies (deep IAM-style policy
  analysis), ACLs, ownership, encryption, versioning, logging, Object Lock,
  lifecycle, website hosting; findings carry severity + confidence + evidence +
  remediation; a security score, and exportable reports
- **Policy Analyzer** — parse/visualize any policy (Principal → Condition → Action →
  Resource → Effect), detect wildcards/cross-account/insecure transport, and answer
  *"why can this principal access this resource?"*
- **Encryption Center** — SSE-S3 / SSE-KMS / DSSE-KMS coverage, KMS key
  distribution, non-compliant buckets, safe re-encryption planning
- **Inventory** — streaming ListObjectsV2/Versions scans into SQLite (bounded
  memory, millions of objects), storage analytics, content classification, exports
- **Cost Analysis** — estimates from a fully configurable pricing model (storage,
  transitions, retrievals, transfer), savings recommendations, lifecycle simulation
- **Lifecycle** — rule analysis, issue detection, flow visualization, simulation
  against real inventory data before applying anything
- **Replication** — rule inspection with an SVG topology view
- **Transfer engine** — multipart copy, parallel workers, adaptive concurrency,
  retries with jittered backoff, checksum verification, resumable SQLite-backed
  state, live dashboard (SSE + polling), abandoned-multipart cleanup
- **Migration Center** — SOURCE → FILTER → TRANSFORM → DESTINATION → VERIFY →
  REPORT, incremental mode, pause/resume/cancel/retry
- **Recovery Center** — plan-first restore of versions, undeletes and Glacier
  restores with cost estimates, conflict detection and explicit confirmation
- **Batch Operations** — build CSV manifests, create real S3 Batch Operations jobs
  (copy/tag/restore/legal-hold/retention), monitor and activate/cancel them
- **Checksum engine** — CRC32, CRC32C, CRC64NVME, SHA1, SHA256 and ETag —
  computed in one streaming pass and verified against S3's own values
- **Performance Lab** — PUT/GET benchmarks with latency percentiles, throughput,
  request rates and history
- **Job Center** — SQLite-persisted background jobs (threads, no Celery/Redis) with
  pause/resume/cancel/retry that survive restarts
- **Reports & Audit** — HTML/Markdown/CSV/JSON reports; an audit log of every
  state-changing operation

## Quick start

```bash
pip install -r requirements.txt
python app.py                 # http://127.0.0.1:5000
```

or via the CLI:

```bash
python -m s3x serve --port 5000
python -m s3x buckets discover
python -m s3x security scan
python -m s3x inventory scan my-bucket --prefix logs/
python -m s3x checksum verify my-bucket path/to/object
```

Credentials come strictly from the **boto3 provider chain** (profiles, environment,
IAM/instance/container roles, SSO). S3X never stores, displays, or logs secret keys.
Switch profiles and regions live from the top bar.

First steps in the UI:

1. Open **Dashboard** → *Refresh discovery* to enumerate and enrich your buckets.
2. Run a **Security scan** for the findings dashboard and score.
3. Start an **Inventory scan** on a bucket to unlock analytics, cost modeling and
   lifecycle simulation.

## Documentation

| Doc | Contents |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Layers, modules, data flow, job engine |
| [SECURITY.md](SECURITY.md) | Credential handling, safety model, audit log |
| [CONFIGURATION.md](CONFIGURATION.md) | config.json, env vars, pricing model |
| [CLI.md](CLI.md) | Every CLI command with examples |
| [API.md](API.md) | REST API reference |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Dev setup, tests, adding features |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common errors and fixes |

## Requirements

- Python 3.11+ (3.12 recommended)
- Flask ≥ 3, boto3/botocore, Jinja2 (see `requirements.txt`)
- No Node.js, no frontend build, no external databases

## Safety model

Every destructive operation (delete, bulk delete, lifecycle apply, metadata
replace, migrations, recovery, batch jobs, multipart aborts) goes through
**dry-run → preview → affected-resource count → explicit confirmation → audit
log with operation ID**. S3X never bypasses IAM, KMS, SCPs, bucket policies or
any other AWS control — a denied call surfaces as *Permission Required*, never
as a workaround. All cost figures are clearly marked estimates from an editable
pricing file.

# S3X Feature Checklist

Status of every major capability. ✅ implemented · 🟡 implemented with a documented
AWS-side dependency/limitation.

## Core platform
- ✅ Flask app factory, blueprints, Jinja templates, custom CSS design system
- ✅ Dark + light themes, responsive layout, sidebar/topbar shell
- ✅ SQLite (WAL) persistence with versioned migrations
- ✅ Structured logging with secret redaction
- ✅ Config file + `S3X_*` env vars; live pricing editing
- ✅ Multi-profile / multi-region switching without restart (boto3 chain only)
- ✅ Global search (buckets, objects, findings, jobs, reports, recovery plans)
- ✅ Command palette (Ctrl+K), toasts, modals, drawers, tabs, skeletons,
  empty/error/permission states, tooltips, SVG charts (donut/bar/line/gauge)

## Discovery & buckets
- ✅ ListBuckets + directory buckets (S3 Express) enumeration
- ✅ Concurrent enrichment: region, versioning, encryption, BPA, policy status,
  ownership, Object Lock, replication, lifecycle, logging, website, tags, policy
- ✅ CloudWatch storage metrics (size, object count, per-class split)
- ✅ Risk scoring per bucket; cached in SQLite for instant loads
- ✅ Bucket explorer: search, filters, sorting, pagination, column visibility,
  bulk select, CSV/JSON/MD/HTML export
- ✅ Bucket detail: 13 tabs incl. raw config view, KMS key inspection

## Objects
- ✅ Folder-style browser, breadcrumbs, server-side pagination (continuation tokens)
- ✅ Filters: prefix, regex, wildcard, size, date, storage class
- ✅ Upload (streamed multipart), presigned download, preview, copy, move,
  delete (single/bulk with type-to-confirm), restore, storage-class change,
  tag editing, metadata replacement
- ✅ Object detail: all metadata, checksums, lock/retention/legal hold, restore
  status, replication status, cache headers
- ✅ Version history: timeline per key, download/restore/compare/undelete,
  permanent version delete
- ✅ Multipart upload listing + abandoned-upload cleanup (dry-run → abort)

## Security & policy
- ✅ Account-wide security scans (jobs) with score + severity counts
- ✅ Checks: BPA, policy status, ACLs (AllUsers/AuthenticatedUsers), ownership,
  bucket policies (deep analysis), TLS enforcement, encryption, versioning,
  logging, Object Lock, lifecycle hygiene, website hosting, replication
- ✅ Findings: ID, severity, resource, title, description, evidence, confidence
  (CONFIRMED/LIKELY/POTENTIAL/UNKNOWN), remediation; export + HTML/MD reports
- ✅ Policy analyzer: normalization, wildcard/cross-account/NotPrincipal/condition
  analysis, flow visualization, KMS + access point policies
- ✅ "Why can this principal access this resource?" explainer (resource-policy
  scope, explicitly caveated)

## Data management
- ✅ Streaming inventory to SQLite (objects or full versions), bounded memory
- ✅ Inventory querying/filtering/sorting/export; AWS S3 Inventory configs surfaced
- ✅ Storage analytics: class distribution, age buckets, largest objects, top
  prefixes, version/delete-marker stats, content classification
- ✅ Cost engine: configurable pricing, storage estimates, transition/retrieval/
  restore/transfer models, savings recommendations, per-inventory analysis
- ✅ Lifecycle: parsing, issue detection, flow visualization, simulation against
  inventory, guarded apply
- ✅ Replication: rule inspection + SVG topology
  (🟡 pending/failed object counts need CloudWatch replication metrics per rule)
- ✅ Encryption center: coverage, KMS distribution, non-compliant buckets,
  re-encryption planning (🟡 object-level encryption status needs HeadObject
  sampling or AWS S3 Inventory reports — surfaced in UI)

## Operations
- ✅ Job engine: threads + queue + SQLite, states queued/running/completed/
  failed/cancelled/paused, cancel/pause/resume/retry, restart survival
- ✅ Transfer engine: single + multipart copy, parallel workers, adaptive
  concurrency, retries w/ jittered backoff, bandwidth token bucket, checksum
  verification, resumable item-level state, live dashboard (SSE + polling)
- ✅ Migration center: filters, key rewrite, incremental diff, preview,
  pause/resume/cancel/retry, verification, report
- ✅ Recovery center: plan-first flows (versions, undelete, Glacier restore) with
  validation, conflicts, cost estimate, confirmation, execution job
- ✅ Batch Operations: manifest writer, job creation (copy/tag/delete-tagging/
  restore/legal-hold/retention), AWS-side confirmation kept, monitor/activate/
  cancel (🟡 requires a user-supplied Batch Operations IAM role, as AWS mandates)
- ✅ Checksum engine: CRC32, CRC32C, CRC64NVME, SHA1, SHA256, ETag/multipart
  ETag; verified/mismatch/unavailable/pending verdicts
- ✅ Performance lab: PUT/GET benchmarks, latency percentiles, throughput,
  req/s, failure counts, history, always-cleanup
- ✅ Access points + Multi-Region Access Points listing and policy analysis
- ✅ Notification graph (Lambda/SQS/SNS/EventBridge, SVG)
- ✅ Reports (security/inventory/cost; HTML/MD/CSV/JSON) + audit log with
  operation IDs

## Interfaces
- ✅ REST API (see API.md) with structured errors and dry-run semantics
- ✅ CLI sharing all services (buckets, security, inventory, transfer, migration,
  recovery, checksum, jobs, serve)
- ✅ 97 pytest tests, all AWS access mocked/stubbed

## Known limitations (surfaced in the UI, not hidden)
- Object-level encryption compliance requires sampling or S3 Inventory reports.
- Replication pending/failure counts require per-rule CloudWatch metrics.
- S3 Batch Operations require a pre-existing IAM role ARN.
- Cost figures are estimates from the local pricing model, not AWS billing.
- The access explainer evaluates resource policies only (no IAM simulation).

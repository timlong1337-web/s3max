# S3X REST API

All endpoints return structured JSON. AWS-backed endpoints wrap results as
`{"ok": bool, "data": …, "unconfigured": bool, "error": {code, message,
category, permission_required, unsupported}}` and mirror the error category in
the HTTP status (403 permission, 404 not-found, 401 credentials/token,
429 throttle, 4xx passthrough, 502 network).

Destructive endpoints are **dry-run by default**: without `"confirm": true`
they return `{"dry_run": true, "requires_confirmation": true, …preview…}`.

## Account & context

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/account` | Active profile, account id, ARN, region, connectivity |
| GET | `/api/profiles` | Available AWS profiles |
| POST | `/api/profile` | Switch profile and/or region `{profile?, region?}` |
| GET | `/api/regions` | S3 regions |
| GET | `/api/dashboard` | Aggregate dashboard payload |
| GET | `/api/search?q=` | Global search (buckets, objects, findings, jobs, reports, plans) |
| GET | `/api/audit` | Audit log |
| GET/POST | `/api/settings`, `/api/settings/pricing` | Runtime config + pricing model |

## Buckets

| Method | Path |
| --- | --- |
| GET | `/api/buckets` — cached list; `q, region, risk, sort, order, limit, offset, format=csv/json/md/html` |
| POST | `/api/buckets/refresh` — discovery job (202 + job_id) |
| GET | `/api/bucket/<b>` — aggregated live inspection (13 config checks) |
| GET | `/api/bucket/<b>/policy` · `/lifecycle` · `/replication` · `/notifications` · `/access-points` · `/inventory-configs` · `/metrics` · `/cost` · `/kms` |
| PUT | `/api/bucket/<b>/tags` |
| GET | `/api/bucket/<b>/multipart-uploads` · POST `/api/bucket/<b>/multipart-cleanup` |

## Objects & versions

| Method | Path |
| --- | --- |
| GET | `/api/bucket/<b>/objects` — one ListObjectsV2 page; `prefix, token, limit, regex, wildcard, storage_class, min_size, max_size, modified_after/before` |
| GET | `/api/object?bucket&key&version` — head + tags + lock + restore + attributes |
| GET | `/api/object/download` — presigned URL · `/api/object/preview` — first bytes |
| POST | `/api/object/upload` (multipart form) · `/copy` · `/move` · `/delete` · `/restore` · `/storage-class` |
| PUT | `/api/object/tags` · `/api/object/metadata` |
| GET | `/api/bucket/<b>/versions` — paged versions + delete markers |
| POST | `/api/version/restore` · `/api/version/undelete` |

## Jobs

| Method | Path |
| --- | --- |
| GET | `/api/jobs` · `/api/job/<id>` · `/api/job/<id>/events` · `/api/job/<id>/items` |
| GET | `/api/job/<id>/stream` — Server-Sent Events progress stream |
| POST | `/api/job/<id>/cancel` · `/pause` · `/resume` · `/retry` · DELETE `/api/job/<id>` |

## Operations

| Method | Path |
| --- | --- |
| POST | `/api/inventory` — start scan; GET `/api/inventory/runs`, `/api/inventory/<run>/objects`, `/analytics`, `/classification`, `/export`, DELETE `/api/inventory/<run>` |
| POST | `/api/security/scan`; GET `/api/security/summary`, `/api/security/findings` |
| POST | `/api/policy/analyze` · `/api/policy/explain` |
| GET | `/api/encryption/overview`; POST `/api/encryption/reencrypt-plan` |
| GET | `/api/cost/overview` · `/api/cost/inventory/<run>` |
| GET | `/api/lifecycle/overview`; POST `/api/lifecycle/simulate` · `/api/lifecycle/apply` |
| GET | `/api/replication/overview` |
| POST | `/api/transfer`; GET `/api/transfers` |
| POST | `/api/migration/preview` · `/api/migration` |
| POST | `/api/recovery/plan` · `/api/recovery/execute`; GET `/api/recovery/plans`, `/api/recovery/plan/<id>` |
| POST | `/api/checksum/verify` |
| GET | `/api/batch/jobs` · `/api/batch/job/<id>`; POST `/api/batch/create` · `/api/batch/job/<id>/status` |
| GET | `/api/access-points` · `/api/access-point/<name>/policy` |
| POST | `/api/benchmark`; GET `/api/benchmarks` |
| GET | `/api/reports`; POST `/api/reports/generate`; GET `/api/report/<id>/download`; DELETE `/api/report/<id>` |

### Example

```bash
curl -s localhost:5000/api/buckets | jq '.items[0]'
curl -s -X POST localhost:5000/api/transfer -H 'Content-Type: application/json' \
  -d '{"items":[{"src_bucket":"a","src_key":"k","dst_bucket":"b","dst_key":"k"}]}'
```

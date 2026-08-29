"""Operations JSON API: jobs, inventory, security, transfers, migration,
recovery, batch, checksums, benchmarks, reports, settings."""

from __future__ import annotations

import json
import time

from flask import Blueprint, Response, jsonify, request, send_file

from ..aws import access_points as aws_access_points
from ..aws import batch as aws_batch
from ..database.models import AuditStore, FindingStore, JobStore
from ..services import (batch_builder, benchmarking, classification, cost_analysis,
                        encryption_analysis, lifecycle_analysis, migration,
                        policy_analysis, recovery, reporting)
from ..services import inventory as inventory_svc
from ..services import transfer as transfer_svc
from ..services.discovery import list_cached_buckets
from ..aws import lifecycle as aws_lifecycle
from ..aws import replication as aws_replication
from .helpers import (aws_response, body, db, engine, json_error, paginate_args,
                      profile_key, require_fields, sm)

api_ops_bp = Blueprint("api_ops", __name__, url_prefix="/api")


def _audit(op: str, resource: str, ok: bool = True, **details):
    AuditStore(db()).record(op, resource=resource, result="ok" if ok else "error",
                            profile=profile_key(), details=details or None)


# ----------------------------------------------------------------- jobs -----

@api_ops_bp.get("/jobs")
def jobs_list():
    limit, offset = paginate_args(default_limit=50)
    store = JobStore(db())
    return jsonify({
        "items": store.list(status=request.args.get("status") or None,
                            kind=request.args.get("kind") or None,
                            limit=limit, offset=offset),
        "counts": store.counts(),
    })


@api_ops_bp.get("/job/<job_id>")
def job_get(job_id):
    job = JobStore(db()).get(job_id)
    if not job:
        return json_error("Job not found", 404)
    if job["kind"] in ("transfer", "migration"):
        job["transfer_stats"] = transfer_svc.item_stats(db(), job_id)
    return jsonify(job)


@api_ops_bp.get("/job/<job_id>/events")
def job_events(job_id):
    after = request.args.get("after", 0, type=int)
    return jsonify({"events": JobStore(db()).events(job_id, after_id=after)})


@api_ops_bp.get("/job/<job_id>/items")
def job_items(job_id):
    limit, offset = paginate_args(default_limit=100)
    status = request.args.get("status")
    sql = "SELECT * FROM transfer_items WHERE job_id=?"
    params = [job_id]
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    return jsonify({"items": db().query(sql, params + [limit, offset])})


@api_ops_bp.post("/job/<job_id>/cancel")
def job_cancel(job_id):
    engine().cancel(job_id)
    _audit("job.cancel", job_id)
    return jsonify({"ok": True})


@api_ops_bp.post("/job/<job_id>/pause")
def job_pause(job_id):
    engine().pause(job_id)
    _audit("job.pause", job_id)
    return jsonify({"ok": True})


@api_ops_bp.post("/job/<job_id>/resume")
def job_resume(job_id):
    ok = engine().resume(job_id)
    _audit("job.resume", job_id, ok)
    return jsonify({"ok": ok}) if ok else json_error(
        "Job cannot be resumed (wrong state or unknown kind)", 409)


@api_ops_bp.post("/job/<job_id>/retry")
def job_retry(job_id):
    ok = engine().retry(job_id)
    _audit("job.retry", job_id, ok)
    return jsonify({"ok": ok}) if ok else json_error("Job cannot be retried", 409)


@api_ops_bp.delete("/job/<job_id>")
def job_delete(job_id):
    store = JobStore(db())
    job = store.get(job_id)
    if not job:
        return json_error("Job not found", 404)
    if job["status"] in ("running", "queued"):
        return json_error("Cancel the job before deleting its record", 409)
    store.delete(job_id)
    _audit("job.delete", job_id)
    return jsonify({"ok": True})


@api_ops_bp.get("/job/<job_id>/stream")
def job_stream(job_id):
    """Server-Sent Events stream of job progress."""
    store = JobStore(db())

    def gen():
        last_event = 0
        for _ in range(1200):  # cap ~10 min per connection
            job = store.get(job_id)
            if not job:
                yield "event: gone\ndata: {}\n\n"
                return
            events = store.events(job_id, after_id=last_event)
            if events:
                last_event = events[-1]["id"]
            payload = {"job": {k: job[k] for k in
                               ("id", "status", "progress", "progress_text", "done_items",
                                "failed_items", "total_items", "done_bytes", "total_bytes",
                                "error")},
                       "events": events}
            yield f"data: {json.dumps(payload)}\n\n"
            if job["status"] in ("completed", "failed", "cancelled", "paused"):
                yield "event: done\ndata: {}\n\n"
                return
            time.sleep(0.5)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------- inventory ----

@api_ops_bp.post("/inventory")
def inventory_start():
    data = body()
    err = require_fields(data, "bucket")
    if err:
        return err
    job_id = engine().submit(
        "inventory", f"Inventory scan — {data['bucket']}", profile=profile_key(),
        params={"profile": profile_key(), "bucket": data["bucket"],
                "prefix": data.get("prefix", ""),
                "include_versions": bool(data.get("include_versions"))})
    _audit("inventory.start", data["bucket"])
    return jsonify({"ok": True, "job_id": job_id}), 202


@api_ops_bp.get("/inventory/runs")
def inventory_runs():
    return jsonify({"items": inventory_svc.list_runs(db(), profile_key(),
                                                     request.args.get("bucket"))})


@api_ops_bp.get("/inventory/<run_id>/objects")
def inventory_objects(run_id):
    limit, offset = paginate_args(default_limit=100, max_limit=1000)
    dm = request.args.get("delete_markers")
    return jsonify(inventory_svc.query_objects(
        db(), run_id, q=request.args.get("q"), prefix=request.args.get("prefix"),
        storage_class=request.args.get("storage_class"),
        min_size=request.args.get("min_size", type=int),
        max_size=request.args.get("max_size", type=int),
        modified_after=request.args.get("modified_after"),
        modified_before=request.args.get("modified_before"),
        delete_markers=None if dm is None else dm == "1",
        sort=request.args.get("sort", "key"), order=request.args.get("order", "asc"),
        limit=limit, offset=offset))


@api_ops_bp.get("/inventory/<run_id>/analytics")
def inventory_analytics(run_id):
    return jsonify(inventory_svc.analytics(db(), run_id))


@api_ops_bp.get("/inventory/<run_id>/classification")
def inventory_classification(run_id):
    return jsonify(classification.classify_run(db(), run_id))


@api_ops_bp.get("/inventory/<run_id>/export")
def inventory_export(run_id):
    fmt = request.args.get("format", "csv")
    rows = db().query(
        "SELECT bucket, key, version_id, is_latest, is_delete_marker, size, etag, "
        "storage_class, last_modified FROM inventory_objects WHERE run_id=? LIMIT 100000",
        (run_id,))
    try:
        content, mime = reporting.export_rows(rows, fmt, f"Inventory {run_id}")
    except ValueError as exc:
        return json_error(str(exc))
    return content, 200, {"Content-Type": mime,
                          "Content-Disposition": f"attachment; filename=inventory-{run_id}.{fmt}"}


@api_ops_bp.delete("/inventory/<run_id>")
def inventory_delete(run_id):
    inventory_svc.delete_run(db(), run_id)
    _audit("inventory.delete", run_id)
    return jsonify({"ok": True})


# -------------------------------------------------------------- security ----

@api_ops_bp.post("/security/scan")
def security_scan():
    job_id = engine().submit("security_scan", "Security scan", profile=profile_key(),
                             params={"profile": profile_key()})
    _audit("security.scan", profile_key())
    return jsonify({"ok": True, "job_id": job_id}), 202


@api_ops_bp.get("/security/summary")
def security_summary():
    store = FindingStore(db())
    scan = store.latest_scan(profile_key())
    if not scan:
        return jsonify({"scan": None})
    return jsonify({"scan": scan})


@api_ops_bp.get("/security/findings")
def security_findings():
    store = FindingStore(db())
    scan_id = request.args.get("scan")
    if not scan_id:
        scan = store.latest_scan(profile_key())
        if not scan:
            return jsonify({"scan": None, "items": []})
        scan_id = scan["id"]
    limit, offset = paginate_args(default_limit=200, max_limit=2000)
    items = store.findings(scan_id, severity=request.args.get("severity") or None,
                           resource=request.args.get("resource") or None,
                           q=request.args.get("q") or None, limit=limit, offset=offset)
    fmt = request.args.get("format")
    if fmt in ("csv", "json", "md", "html"):
        content, mime = reporting.export_rows(items, fmt, "S3X Security Findings")
        return content, 200, {"Content-Type": mime,
                              "Content-Disposition": f"attachment; filename=findings.{fmt}"}
    return jsonify({"scan": scan_id, "items": items})


# ---------------------------------------------------------------- policy ----

@api_ops_bp.post("/policy/analyze")
def policy_analyze():
    data = body()
    policy = data.get("policy")
    if isinstance(policy, str):
        try:
            policy = json.loads(policy)
        except json.JSONDecodeError as exc:
            return json_error(f"Policy is not valid JSON: {exc}")
    if not isinstance(policy, dict):
        return json_error("Body must include a 'policy' object or JSON string")
    ident = sm().identity()
    owner = ident.data.get("account_id") if ident.ok and ident.data else None
    return jsonify(policy_analysis.analyze_policy(
        policy, owner_account=data.get("owner_account") or owner,
        resource_name=data.get("resource", "")))


@api_ops_bp.post("/policy/explain")
def policy_explain():
    data = body()
    err = require_fields(data, "policy", "principal", "action", "resource")
    if err:
        return err
    policy = data["policy"]
    if isinstance(policy, str):
        try:
            policy = json.loads(policy)
        except json.JSONDecodeError as exc:
            return json_error(f"Policy is not valid JSON: {exc}")
    return jsonify(policy_analysis.explain_access(
        policy, data["principal"], data["action"], data["resource"]))


# ------------------------------------------------------------- encryption ---

@api_ops_bp.get("/encryption/overview")
def encryption_overview():
    return jsonify(encryption_analysis.account_encryption_overview(db(), profile_key()))


@api_ops_bp.post("/encryption/reencrypt-plan")
def reencrypt_plan():
    data = body()
    err = require_fields(data, "run_id", "bucket", "target")
    if err:
        return err
    return jsonify(encryption_analysis.reencryption_plan(
        db(), data["run_id"], data["bucket"], data["target"], data.get("kms_key")))


# ------------------------------------------------------------------ cost ----

@api_ops_bp.get("/cost/overview")
def cost_overview():
    return jsonify(cost_analysis.account_cost_overview(db(), profile_key()))


@api_ops_bp.get("/cost/inventory/<run_id>")
def cost_inventory(run_id):
    return jsonify(cost_analysis.inventory_cost_analysis(db(), run_id))


# ------------------------------------------------------------- lifecycle ----

@api_ops_bp.get("/lifecycle/overview")
def lifecycle_overview():
    rows = list_cached_buckets(db(), profile_key())
    out = []
    for r in rows:
        out.append({"bucket": r["name"], "region": r["region"],
                    "rules": r["lifecycle_rules"] or 0,
                    "versioning": r["versioning"], "bytes": r["total_bytes"] or 0})
    return jsonify({"buckets": out,
                    "with_rules": sum(1 for r in out if r["rules"]),
                    "without_rules": sum(1 for r in out if not r["rules"])})


@api_ops_bp.post("/lifecycle/simulate")
def lifecycle_simulate():
    data = body()
    err = require_fields(data, "run_id", "rules")
    if err:
        return err
    return jsonify(lifecycle_analysis.simulate(db(), data["run_id"], data["rules"]))


@api_ops_bp.post("/lifecycle/apply")
def lifecycle_apply():
    data = body()
    err = require_fields(data, "bucket", "rules")
    if err:
        return err
    analysis = lifecycle_analysis.analyze_rules(data["rules"], data["bucket"])
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "analysis": analysis,
                        "warning": "Applying replaces the bucket's entire lifecycle "
                                   "configuration."})
    res = aws_lifecycle.put_lifecycle(sm(), data["bucket"], data["rules"])
    _audit("lifecycle.apply", data["bucket"], res.ok, rules=len(data["rules"]))
    return aws_response(res)


# ------------------------------------------------------------ replication ---

@api_ops_bp.get("/replication/overview")
def replication_overview():
    rows = list_cached_buckets(db(), profile_key())
    topology = []
    for r in rows:
        if not r["replication"]:
            continue
        res = aws_replication.get_replication(sm(), r["name"])
        if res.ok and res.data:
            topology.append({"bucket": r["name"], "region": r["region"],
                             "role": res.data.get("role"),
                             "rules": res.data.get("rules", [])})
    return jsonify({"topology": topology,
                    "replicated_buckets": len(topology),
                    "total_buckets": len(rows)})


# --------------------------------------------------------------- transfer ---

@api_ops_bp.post("/transfer")
def transfer_create():
    data = body()
    items = data.get("items") or []
    if not items:
        return json_error("items[] is required: [{src_bucket, src_key, dst_bucket, dst_key}]")
    for it in items:
        if not all(it.get(f) for f in ("src_bucket", "src_key", "dst_bucket", "dst_key")):
            return json_error("Every item needs src_bucket, src_key, dst_bucket, dst_key")
    title = data.get("title") or (
        f"Transfer {len(items)} object(s) → {items[0]['dst_bucket']}")
    job_id = engine().submit("transfer", title, profile=profile_key(),
                             params={"profile": profile_key(), "items": items,
                                     "verify": data.get("verify", True)})
    _audit("transfer.create", title, count=len(items))
    return jsonify({"ok": True, "job_id": job_id}), 202


@api_ops_bp.get("/transfers")
def transfers_list():
    store = JobStore(db())
    jobs = [j for j in store.list(limit=100)
            if j["kind"] in ("transfer", "migration")]
    for j in jobs:
        j["transfer_stats"] = transfer_svc.item_stats(db(), j["id"])
    return jsonify({"items": jobs})


# --------------------------------------------------------------- migration --

@api_ops_bp.post("/migration/preview")
def migration_preview():
    data = body()
    spec = data.get("spec") or {}
    err = require_fields(spec, "src_bucket", "dst_bucket")
    if err:
        return err
    try:
        return jsonify(migration.preview_migration(sm(), spec, profile_key() if
                       profile_key() != "__default__" else None))
    except Exception as exc:
        return json_error(f"Preview failed: {exc}", 502)


@api_ops_bp.post("/migration")
def migration_create():
    data = body()
    spec = data.get("spec") or {}
    err = require_fields(spec, "src_bucket", "dst_bucket")
    if err:
        return err
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "note": "POST again with confirm=true to launch the migration job."})
    title = f"Migration {spec['src_bucket']}/{spec.get('src_prefix', '')} → " \
            f"{spec['dst_bucket']}/{spec.get('dst_prefix', '')}"
    job_id = engine().submit("migration", title, profile=profile_key(),
                             params={"profile": profile_key(), "spec": spec})
    _audit("migration.create", title)
    return jsonify({"ok": True, "job_id": job_id}), 202


# ---------------------------------------------------------------- recovery --

@api_ops_bp.post("/recovery/plan")
def recovery_plan_create():
    data = body()
    err = require_fields(data, "bucket", "kind", "items")
    if err:
        return err
    try:
        plan = recovery.build_plan(sm(), db(), profile_key(), data["bucket"],
                                   data["kind"], data["items"], data.get("options"))
    except ValueError as exc:
        return json_error(str(exc))
    _audit("recovery.plan", f"{data['bucket']} ({data['kind']})",
           items=plan["items_selected"])
    return jsonify(plan)


@api_ops_bp.get("/recovery/plans")
def recovery_plans():
    return jsonify({"items": recovery.list_plans(db(), profile_key())})


@api_ops_bp.get("/recovery/plan/<plan_id>")
def recovery_plan_get(plan_id):
    plan = recovery.get_plan(db(), plan_id)
    if not plan:
        return json_error("Plan not found", 404)
    return jsonify(plan)


@api_ops_bp.post("/recovery/execute")
def recovery_execute():
    data = body()
    err = require_fields(data, "plan_id")
    if err:
        return err
    plan = recovery.get_plan(db(), data["plan_id"])
    if not plan:
        return json_error("Plan not found", 404)
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "plan": {k: plan[k] for k in ("id", "bucket", "kind", "item_count",
                                                      "total_bytes", "est_cost", "conflicts")}})
    job_id = engine().submit("recovery", f"Recovery — {plan['kind']} on {plan['bucket']}",
                             profile=profile_key(),
                             params={"profile": profile_key(), "plan_id": data["plan_id"]})
    _audit("recovery.execute", data["plan_id"])
    return jsonify({"ok": True, "job_id": job_id}), 202


# ---------------------------------------------------------------- checksum --

@api_ops_bp.post("/checksum/verify")
def checksum_verify():
    data = body()
    items = data.get("items") or ([{"bucket": data.get("bucket"), "key": data.get("key"),
                                    "version_id": data.get("version_id")}]
                                  if data.get("bucket") and data.get("key") else [])
    if not items:
        return json_error("bucket+key or items[] required")
    job_id = engine().submit("checksum", f"Checksum verify {len(items)} object(s)",
                             profile=profile_key(),
                             params={"profile": profile_key(), "items": items,
                                     "max_bytes": data.get("max_bytes", 5 * 1024 ** 3)})
    _audit("checksum.verify", f"{len(items)} objects")
    return jsonify({"ok": True, "job_id": job_id}), 202


# ------------------------------------------------------------------- batch --

@api_ops_bp.get("/batch/jobs")
def batch_jobs():
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    return aws_response(aws_batch.list_jobs(sm(), ident.data["account_id"],
                                            region=request.args.get("region")))


@api_ops_bp.get("/batch/job/<job_id>")
def batch_job(job_id):
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    return aws_response(aws_batch.describe_job(sm(), ident.data["account_id"], job_id,
                                               region=request.args.get("region")))


@api_ops_bp.post("/batch/create")
def batch_create():
    data = body()
    err = require_fields(data, "kind", "manifest_bucket", "report_bucket", "role_arn", "items")
    if err:
        return err
    if data["kind"] not in batch_builder.SUPPORTED_OPERATIONS:
        return json_error(f"Unsupported operation '{data['kind']}'. Supported: "
                          f"{', '.join(batch_builder.SUPPORTED_OPERATIONS)}")
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "preview": {"operation": data["kind"],
                                    "objects": len(data["items"]),
                                    "sample": data["items"][:20]},
                        "note": "AWS-side ConfirmationRequired stays enabled; the job will await "
                                "activation in AWS after creation."})
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    account = ident.data["account_id"]
    from ..database.models import new_id
    manifest_key = f"s3x-batch-manifests/{new_id('mf')}.csv"
    man = batch_builder.write_manifest(sm(), data["manifest_bucket"], manifest_key,
                                       data["items"])
    if not man.ok:
        return aws_response(man)
    res = batch_builder.create_batch_job(
        sm(), account, kind=data["kind"], options=data.get("options", {}),
        manifest_arn=man.data["arn"], manifest_etag=man.data["etag"],
        manifest_fields=man.data["fields"], report_bucket=data["report_bucket"],
        role_arn=data["role_arn"], description=data.get("description", "S3X batch job"),
        region=data.get("region"))
    _audit("batch.create", data["kind"], res.ok, objects=len(data["items"]))
    return aws_response(res, 201)


@api_ops_bp.post("/batch/job/<job_id>/status")
def batch_update_status(job_id):
    data = body()
    err = require_fields(data, "status")
    if err:
        return err
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    res = aws_batch.update_job_status(sm(), ident.data["account_id"], job_id,
                                      data["status"], data.get("reason", ""),
                                      region=data.get("region"))
    _audit("batch.status", job_id, res.ok, status=data["status"])
    return aws_response(res)


# ----------------------------------------------------------- access points --

@api_ops_bp.get("/access-points")
def access_points():
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    account = ident.data["account_id"]
    res = aws_access_points.list_access_points(sm(), account,
                                               region=request.args.get("region"))
    out = res.to_dict()
    mrap = aws_access_points.list_multi_region_access_points(sm(), account)
    out["mrap"] = mrap.to_dict()
    return jsonify(out)


@api_ops_bp.get("/access-point/<name>/policy")
def access_point_policy(name):
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    res = aws_access_points.get_access_point_policy(
        sm(), ident.data["account_id"], name, region=request.args.get("region"))
    out = res.to_dict()
    if res.ok and res.data:
        out["analysis"] = policy_analysis.analyze_policy(
            res.data, owner_account=ident.data["account_id"], resource_name=name)
    return jsonify(out)


# -------------------------------------------------------------- benchmarks --

@api_ops_bp.post("/benchmark")
def benchmark_create():
    data = body()
    err = require_fields(data, "bucket")
    if err:
        return err
    job_id = engine().submit(
        "benchmark", f"Benchmark {data.get('operation', 'put')} — {data['bucket']}",
        profile=profile_key(),
        params={"profile": profile_key(), "bucket": data["bucket"],
                "operation": data.get("operation", "put"),
                "object_size": int(data.get("object_size", 1024 * 1024)),
                "object_count": int(data.get("object_count", 20)),
                "concurrency": int(data.get("concurrency", 4))})
    _audit("benchmark.start", data["bucket"])
    return jsonify({"ok": True, "job_id": job_id}), 202


@api_ops_bp.get("/benchmarks")
def benchmarks_list():
    return jsonify({"items": benchmarking.list_benchmarks(db())})


# ----------------------------------------------------------------- reports --

@api_ops_bp.get("/reports")
def reports_list():
    return jsonify({"items": reporting.list_reports(db())})


@api_ops_bp.post("/reports/generate")
def reports_generate():
    data = body()
    kind = data.get("kind")
    fmt = data.get("format", "html")
    if fmt not in reporting.EXPORT_FORMATS:
        return json_error(f"format must be one of {reporting.EXPORT_FORMATS}")
    try:
        if kind == "security":
            out = reporting.security_report(db(), profile_key(), fmt)
        elif kind == "inventory":
            err = require_fields(data, "run_id")
            if err:
                return err
            out = reporting.inventory_report(db(), data["run_id"], profile_key(), fmt)
        elif kind == "cost":
            out = reporting.cost_report(db(), profile_key(), fmt)
        else:
            return json_error("kind must be one of: security, inventory, cost")
    except ValueError as exc:
        return json_error(str(exc), 409)
    _audit("report.generate", kind)
    return jsonify({"ok": True, **out}), 201


@api_ops_bp.get("/report/<report_id>/download")
def report_download(report_id):
    rpt = reporting.get_report(db(), report_id)
    if not rpt:
        return json_error("Report not found", 404)
    mime = {"html": "text/html", "md": "text/markdown", "csv": "text/csv",
            "json": "application/json"}.get(rpt["format"], "text/plain")
    return send_file(rpt["path"], mimetype=mime,
                     download_name=f"{rpt['kind']}-{report_id}.{rpt['format']}",
                     as_attachment=request.args.get("dl") == "1")


@api_ops_bp.delete("/report/<report_id>")
def report_delete(report_id):
    reporting.delete_report(db(), report_id)
    _audit("report.delete", report_id)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- settings --

@api_ops_bp.get("/settings")
def settings_get():
    from ..config import get_config
    cfg = get_config()
    return jsonify({
        "config": {k: v for k, v in cfg.to_dict().items() if k != "extras"},
        "pricing": cost_analysis.load_pricing(),
        "note": "Runtime config comes from config/config.json + S3X_* env vars. "
                "Secrets are never stored here.",
    })


@api_ops_bp.post("/settings/pricing")
def settings_pricing():
    data = body()
    pricing = data.get("pricing")
    if not isinstance(pricing, dict):
        return json_error("Body must include a 'pricing' object")
    from pathlib import Path
    from ..config import get_config
    try:
        Path(get_config().pricing_path).write_text(json.dumps(pricing, indent=2))
    except OSError as exc:
        return json_error(f"Could not write pricing file: {exc}", 500)
    _audit("settings.pricing.update", get_config().pricing_path)
    return jsonify({"ok": True})

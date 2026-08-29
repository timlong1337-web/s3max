"""Core JSON API: account, profiles, dashboard, buckets, bucket detail, search."""

from __future__ import annotations

import json

from flask import Blueprint, jsonify, request

from ..aws import accounts as aws_accounts
from ..aws import access_points as aws_access_points
from ..aws import buckets as aws_buckets
from ..aws import encryption as aws_encryption
from ..aws import inventory as aws_inventory
from ..aws import lifecycle as aws_lifecycle
from ..aws import metrics as aws_metrics
from ..aws import notifications as aws_notifications
from ..aws import object_lock as aws_object_lock
from ..aws import policies as aws_policies
from ..aws import replication as aws_replication
from ..database.models import AuditStore
from ..services import cost_analysis, discovery, lifecycle_analysis, policy_analysis
from ..services import search as search_svc
from ..services.reporting import export_rows
from .helpers import (aws_response, body, db, engine, json_error, paginate_args,
                      profile_key, sm)

api_bp = Blueprint("api", __name__, url_prefix="/api")


# ------------------------------------------------------------- account ------

@api_bp.get("/account")
def account():
    return jsonify(aws_accounts.account_summary(sm()))


@api_bp.get("/profiles")
def profiles():
    return jsonify({
        "profiles": aws_accounts.profile_overview(sm()),
        "active": sm().active_profile,
        "region": sm().active_region,
    })


@api_bp.post("/profile")
def switch_profile():
    data = body()
    profile = data.get("profile", "<keep>")
    if profile == "(default chain)":
        profile = None
    region = data.get("region")
    sm().set_active(profile=profile if "profile" in data else "<keep>", region=region)
    sm().clear_caches()
    AuditStore(db()).record("profile.switch", resource=str(profile),
                            profile=profile_key())
    return jsonify(aws_accounts.account_summary(sm()))


@api_bp.get("/regions")
def regions():
    return aws_response(aws_accounts.list_regions(sm()))


# ----------------------------------------------------------- dashboard ------

@api_bp.get("/dashboard")
def dashboard():
    d = db()
    summary = discovery.dashboard_summary(d, profile_key())
    from ..database.models import FindingStore, JobStore
    scan = FindingStore(d).latest_scan(profile_key())
    jobs = JobStore(d).counts()
    cost = cost_analysis.account_cost_overview(d, profile_key())
    return jsonify({
        "account": aws_accounts.account_summary(sm()),
        "summary": summary,
        "security": ({
            "scan_id": scan["id"], "score": scan["score"],
            "critical": scan["critical"], "high": scan["high"],
            "medium": scan["medium"], "low": scan["low"], "info": scan["info"],
            "finished_at": scan["finished_at"],
        } if scan else None),
        "jobs": {
            "running": jobs.get("running", 0), "queued": jobs.get("queued", 0),
            "failed": jobs.get("failed", 0), "completed": jobs.get("completed", 0),
            "paused": jobs.get("paused", 0),
        },
        "cost": {"monthly_total": cost["monthly_total"], "currency": cost["currency"],
                 "estimate": True},
    })


# ------------------------------------------------------------- buckets ------

@api_bp.get("/buckets")
def buckets_list():
    d = db()
    rows = discovery.list_cached_buckets(d, profile_key())
    q = (request.args.get("q") or "").lower()
    region = request.args.get("region")
    risk = request.args.get("risk")
    if q:
        rows = [r for r in rows if q in r["name"].lower()
                or any(q in f"{k}={v}".lower() for k, v in (r["tags"] or {}).items())]
    if region:
        rows = [r for r in rows if r["region"] == region]
    if risk:
        rows = [r for r in rows if r["risk_level"] == risk]
    sort = request.args.get("sort", "name")
    order = request.args.get("order", "asc")
    keymap = {
        "name": lambda r: r["name"],
        "region": lambda r: r["region"] or "",
        "created": lambda r: r["created_at"] or "",
        "objects": lambda r: r["object_count"] or 0,
        "size": lambda r: r["total_bytes"] or 0,
        "risk": lambda r: r["risk_score"] or 0,
    }
    rows.sort(key=keymap.get(sort, keymap["name"]), reverse=(order == "desc"))
    limit, offset = paginate_args(default_limit=50)
    total = len(rows)
    fmt = request.args.get("format")
    if fmt in ("csv", "json", "md", "html"):
        export = [{k: r.get(k) for k in ("name", "region", "bucket_type", "created_at",
                                          "object_count", "total_bytes", "versioning",
                                          "encryption_type", "public_access", "object_lock",
                                          "replication", "lifecycle_rules", "risk_level")}
                  for r in rows]
        content, mime = export_rows(export, fmt, "S3X Buckets")
        return content, 200, {"Content-Type": mime,
                              "Content-Disposition": f"attachment; filename=buckets.{fmt}"}
    return jsonify({"total": total, "items": rows[offset:offset + limit],
                    "limit": limit, "offset": offset,
                    "refreshed_at": max((r["refreshed_at"] or "" for r in rows), default=None)})


@api_bp.post("/buckets/refresh")
def buckets_refresh():
    job_id = engine().submit("discovery", "Bucket discovery & enrichment",
                             profile=profile_key(),
                             params={"profile": profile_key(),
                                     "with_metrics": body().get("with_metrics", True)})
    return jsonify({"ok": True, "job_id": job_id}), 202


@api_bp.get("/bucket/<bucket>")
def bucket_detail(bucket):
    """Aggregated live inspection of one bucket for the detail page."""
    s = sm()
    cached = db().query_one(
        "SELECT * FROM buckets_cache WHERE profile=? AND name=?", (profile_key(), bucket))
    detail = {
        "name": bucket,
        "region": s.bucket_region(bucket),
        "cached": None,
    }
    if cached:
        cached["tags"] = json.loads(cached.pop("tags_json") or "{}")
        cached["errors"] = json.loads(cached.pop("errors_json") or "{}")
        cached["bpa"] = json.loads(cached.pop("bpa_json") or "null")
        detail["cached"] = cached
    checks = {
        "versioning": aws_buckets.get_versioning(s, bucket),
        "encryption": aws_encryption.get_bucket_encryption(s, bucket),
        "public_access_block": aws_buckets.get_public_access_block(s, bucket),
        "policy_status": aws_buckets.get_policy_status(s, bucket),
        "ownership": aws_buckets.get_ownership_controls(s, bucket),
        "logging": aws_buckets.get_logging(s, bucket),
        "website": aws_buckets.get_website(s, bucket),
        "cors": aws_buckets.get_cors(s, bucket),
        "accelerate": aws_buckets.get_accelerate(s, bucket),
        "request_payment": aws_buckets.get_request_payment(s, bucket),
        "tags": aws_buckets.get_tagging(s, bucket),
        "object_lock": aws_object_lock.get_object_lock_configuration(s, bucket),
        "acl": aws_buckets.get_acl(s, bucket),
    }
    detail["checks"] = {k: v.to_dict() for k, v in checks.items()}
    return jsonify(detail)


@api_bp.get("/bucket/<bucket>/policy")
def bucket_policy(bucket):
    res = aws_policies.get_bucket_policy(sm(), bucket)
    out = res.to_dict()
    if res.ok and res.data:
        ident = sm().identity()
        owner = ident.data.get("account_id") if ident.ok and ident.data else None
        out["analysis"] = policy_analysis.analyze_policy(res.data, owner_account=owner,
                                                         resource_name=bucket)
    return jsonify(out)


@api_bp.get("/bucket/<bucket>/lifecycle")
def bucket_lifecycle(bucket):
    res = aws_lifecycle.get_lifecycle(sm(), bucket)
    out = res.to_dict()
    if res.ok:
        out["analysis"] = lifecycle_analysis.analyze_rules(res.data or [], bucket)
    return jsonify(out)


@api_bp.get("/bucket/<bucket>/replication")
def bucket_replication(bucket):
    return aws_response(aws_replication.get_replication(sm(), bucket))


@api_bp.get("/bucket/<bucket>/notifications")
def bucket_notifications(bucket):
    return aws_response(aws_notifications.get_notifications(sm(), bucket))


@api_bp.get("/bucket/<bucket>/access-points")
def bucket_access_points(bucket):
    ident = sm().identity()
    if not (ident.ok and ident.data):
        return aws_response(ident)
    region = sm().bucket_region(bucket)
    res = aws_access_points.list_access_points(sm(), ident.data["account_id"], bucket, region)
    return aws_response(res)


@api_bp.get("/bucket/<bucket>/inventory-configs")
def bucket_inventory_configs(bucket):
    return aws_response(aws_inventory.list_inventory_configurations(sm(), bucket))


@api_bp.get("/bucket/<bucket>/metrics")
def bucket_metrics(bucket):
    region = sm().bucket_region(bucket)
    return aws_response(aws_metrics.bucket_storage_metrics(sm(), bucket, region))


@api_bp.get("/bucket/<bucket>/cost")
def bucket_cost(bucket):
    region = sm().bucket_region(bucket)
    m = aws_metrics.bucket_storage_metrics(sm(), bucket, region)
    if not m.ok:
        return aws_response(m)
    est = cost_analysis.estimate_bucket_storage_cost(m.data["by_class"] or
                                                     {"STANDARD": m.data["total_bytes"]})
    return jsonify({"ok": True, "metrics": m.data, "estimate": est,
                    "note": "Costs are estimates from the configurable pricing model."})


@api_bp.put("/bucket/<bucket>/tags")
def bucket_put_tags(bucket):
    data = body()
    tags = data.get("tags")
    if not isinstance(tags, dict):
        return json_error("Body must include a 'tags' object")
    res = aws_buckets.put_tagging(sm(), bucket, tags)
    AuditStore(db()).record("bucket.tags.update", resource=bucket,
                            result="ok" if res.ok else "error", profile=profile_key())
    return aws_response(res)


@api_bp.get("/bucket/<bucket>/kms")
def bucket_kms(bucket):
    enc = aws_encryption.get_bucket_encryption(sm(), bucket)
    if not (enc.ok and enc.data and enc.data.get("kms_key")):
        return jsonify({"ok": True, "data": None, "unconfigured": True})
    region = sm().bucket_region(bucket)
    key = aws_encryption.describe_kms_key(sm(), enc.data["kms_key"], region)
    out = key.to_dict()
    if key.ok:
        pol = aws_encryption.get_kms_key_policy(sm(), enc.data["kms_key"], region)
        if pol.ok and pol.data:
            out["policy_analysis"] = policy_analysis.analyze_policy(
                pol.data, resource_name=enc.data["kms_key"])
    return jsonify(out)


# --------------------------------------------------------------- search -----

@api_bp.get("/search")
def global_search():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"query": q, "results": [], "count": 0})
    return jsonify(search_svc.global_search(db(), profile_key(), q))


# ---------------------------------------------------------------- audit -----

@api_bp.get("/audit")
def audit_log():
    limit, offset = paginate_args(default_limit=100)
    return jsonify({"items": AuditStore(db()).list(limit=limit, offset=offset)})

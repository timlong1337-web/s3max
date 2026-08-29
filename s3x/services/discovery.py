"""Bucket discovery: enumerate buckets, enrich each with configuration state,
and cache results in SQLite so the UI stays fast on accounts with many buckets.

Enrichment is bounded-concurrency (ThreadPoolExecutor) and each probe is
independent — a denied call records "permission" for that column instead of
failing the bucket.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..aws import buckets as aws_buckets
from ..aws import encryption as aws_encryption
from ..aws import lifecycle as aws_lifecycle
from ..aws import metrics as aws_metrics
from ..aws import object_lock as aws_object_lock
from ..aws import policies as aws_policies
from ..aws import replication as aws_replication
from ..aws.session import SessionManager
from ..database.database import Database

log = logging.getLogger("s3x.discovery")

ENRICH_CONCURRENCY = 8


def list_cached_buckets(db: Database, profile: str | None) -> list[dict]:
    rows = db.query("SELECT * FROM buckets_cache WHERE profile=? ORDER BY name",
                    (profile or "__default__",))
    for r in rows:
        r["tags"] = json.loads(r.pop("tags_json") or "{}")
        r["errors"] = json.loads(r.pop("errors_json") or "{}")
        r["bpa"] = json.loads(r.pop("bpa_json") or "null")
    return rows


def discover_buckets(sm: SessionManager, db: Database, profile: str | None = None,
                     enrich: bool = True, with_metrics: bool = True,
                     progress_cb=None, checkpoint=None) -> dict:
    """Enumerate + enrich all buckets; returns summary. Cache rows are upserted."""
    profile_key = profile or sm.active_profile or "__default__"
    listed = aws_buckets.list_buckets(sm, profile)
    if not listed.ok:
        return {"ok": False, "error": listed.error.to_dict() if listed.error else None}
    bucket_rows = listed.data or []

    # Directory buckets (S3 Express) — best effort in the active region
    dir_res = aws_buckets.list_directory_buckets(sm, profile=profile)
    if dir_res.ok and dir_res.data:
        bucket_rows += dir_res.data

    results: list[dict] = []
    total = len(bucket_rows)
    done = 0

    def _enrich(b: dict) -> dict:
        return enrich_bucket(sm, b, profile, with_metrics=with_metrics) if enrich else {
            **b, "errors": {}}

    with ThreadPoolExecutor(max_workers=ENRICH_CONCURRENCY,
                            thread_name_prefix="s3x-disc") as pool:
        futures = {pool.submit(_enrich, b): b for b in bucket_rows}
        for fut in as_completed(futures):
            if checkpoint:
                checkpoint()
            try:
                results.append(fut.result())
            except Exception as exc:  # keep discovery resilient per-bucket
                b = futures[fut]
                log.warning("Enrich failed for %s: %s", b["name"], exc)
                results.append({**b, "errors": {"enrich": str(exc)}})
            done += 1
            if progress_cb:
                progress_cb(done, total)

    _upsert_cache(db, profile_key, results)
    return {"ok": True, "count": len(results), "buckets": results}


def enrich_bucket(sm: SessionManager, bucket: dict, profile: str | None,
                  with_metrics: bool = True) -> dict:
    name = bucket["name"]
    out = dict(bucket)
    errors: dict[str, str] = {}

    def _grab(label: str, res):
        if res.ok:
            return res.data, res.unconfigured
        if res.error:
            errors[label] = res.error.category
        return None, False

    out["region"] = bucket.get("region") or sm.bucket_region(name, profile)

    ver, _ = _grab("versioning", aws_buckets.get_versioning(sm, name, profile))
    out["versioning"] = (ver or {}).get("status", "Unknown" if "versioning" in errors else "Disabled")

    enc, enc_unset = _grab("encryption", aws_encryption.get_bucket_encryption(sm, name, profile))
    if enc:
        out["encryption_type"] = enc.get("sse_algorithm")
        out["kms_key"] = enc.get("kms_key")
    else:
        out["encryption_type"] = "None" if enc_unset else ("Unknown" if "encryption" in errors else "None")
        out["kms_key"] = None

    bpa, bpa_unset = _grab("bpa", aws_buckets.get_public_access_block(sm, name, profile))
    out["bpa"] = bpa
    status, _ = _grab("policy_status", aws_buckets.get_policy_status(sm, name, profile))
    if bpa and all(bpa.values()):
        out["public_access"] = "Blocked"
    elif status and status.get("is_public"):
        out["public_access"] = "Public"
    elif "bpa" in errors and "policy_status" in errors:
        out["public_access"] = "Unknown"
    else:
        out["public_access"] = "Partial" if bpa else "Not blocked"

    lock, _ = _grab("object_lock", aws_object_lock.get_object_lock_configuration(sm, name, profile))
    out["object_lock"] = "Enabled" if (lock or {}).get("enabled") else (
        "Unknown" if "object_lock" in errors else "Disabled")

    repl, _ = _grab("replication", aws_replication.get_replication(sm, name, profile))
    out["replication"] = 1 if (repl or {}).get("rules") else 0

    lc, _ = _grab("lifecycle", aws_lifecycle.get_lifecycle(sm, name, profile))
    out["lifecycle_rules"] = len(lc or [])

    logging_res, _ = _grab("logging", aws_buckets.get_logging(sm, name, profile))
    out["logging_enabled"] = 1 if (logging_res or {}).get("enabled") else 0

    pol, pol_unset = _grab("policy", aws_policies.get_bucket_policy(sm, name, profile))
    out["policy_present"] = 1 if pol else 0

    tags, _ = _grab("tags", aws_buckets.get_tagging(sm, name, profile))
    out["tags"] = tags or {}

    web = aws_buckets.get_website(sm, name, profile)
    out["website_enabled"] = 1 if (web.ok and web.data and not web.unconfigured) else 0
    if not web.ok and web.error:
        errors["website"] = web.error.category

    if with_metrics and out.get("region"):
        m = aws_metrics.bucket_storage_metrics(sm, name, out["region"], profile)
        if m.ok and m.data:
            out["object_count"] = m.data["object_count"]
            out["total_bytes"] = m.data["total_bytes"]
            out["by_class"] = m.data["by_class"]
        elif m.error:
            errors["metrics"] = m.error.category

    out["risk_score"], out["risk_level"] = _risk(out)
    out["errors"] = errors
    return out


def _risk(b: dict) -> tuple[int, str]:
    score = 0
    if b.get("public_access") == "Public":
        score += 50
    elif b.get("public_access") in ("Not blocked", "Partial"):
        score += 15
    if b.get("encryption_type") in ("None", None):
        score += 15
    if b.get("versioning") != "Enabled":
        score += 10
    if not b.get("logging_enabled"):
        score += 5
    if b.get("website_enabled"):
        score += 10
    if b.get("lifecycle_rules", 0) == 0:
        score += 3
    level = ("CRITICAL" if score >= 50 else "HIGH" if score >= 30
             else "MEDIUM" if score >= 15 else "LOW")
    return score, level


def _upsert_cache(db: Database, profile_key: str, buckets: list[dict]) -> None:
    rows = []
    for b in buckets:
        rows.append((
            profile_key, b["name"], b.get("region"), b.get("created"),
            b.get("type", "general"), b.get("versioning"), b.get("encryption_type"),
            b.get("kms_key"), b.get("public_access"), json.dumps(b.get("bpa")),
            b.get("object_lock"), b.get("replication", 0), b.get("lifecycle_rules", 0),
            b.get("logging_enabled", 0), b.get("website_enabled", 0),
            b.get("policy_present", 0), json.dumps(b.get("tags", {})),
            b.get("object_count"), b.get("total_bytes"),
            b.get("risk_score"), b.get("risk_level"), json.dumps(b.get("errors", {})),
        ))
    db.executemany(
        "INSERT INTO buckets_cache(profile, name, region, created_at, bucket_type, versioning, "
        "encryption_type, kms_key, public_access, bpa_json, object_lock, replication, "
        "lifecycle_rules, logging_enabled, website_enabled, policy_present, tags_json, "
        "object_count, total_bytes, risk_score, risk_level, errors_json, refreshed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, datetime('now')) "
        "ON CONFLICT(profile, name) DO UPDATE SET "
        "region=excluded.region, created_at=excluded.created_at, bucket_type=excluded.bucket_type, "
        "versioning=excluded.versioning, encryption_type=excluded.encryption_type, "
        "kms_key=excluded.kms_key, public_access=excluded.public_access, bpa_json=excluded.bpa_json, "
        "object_lock=excluded.object_lock, replication=excluded.replication, "
        "lifecycle_rules=excluded.lifecycle_rules, logging_enabled=excluded.logging_enabled, "
        "website_enabled=excluded.website_enabled, policy_present=excluded.policy_present, "
        "tags_json=excluded.tags_json, object_count=excluded.object_count, "
        "total_bytes=excluded.total_bytes, risk_score=excluded.risk_score, "
        "risk_level=excluded.risk_level, errors_json=excluded.errors_json, "
        "refreshed_at=excluded.refreshed_at",
        rows)
    # remove buckets that vanished
    names = [b["name"] for b in buckets]
    existing = [r["name"] for r in db.query(
        "SELECT name FROM buckets_cache WHERE profile=?", (profile_key,))]
    stale = set(existing) - set(names)
    for name in stale:
        db.execute("DELETE FROM buckets_cache WHERE profile=? AND name=?", (profile_key, name))


def dashboard_summary(db: Database, profile: str | None) -> dict:
    key = profile or "__default__"
    rows = list_cached_buckets(db, key)
    total_bytes = sum(r["total_bytes"] or 0 for r in rows)
    total_objects = sum(r["object_count"] or 0 for r in rows)
    n = len(rows)

    def cov(pred) -> float:
        return round(100.0 * sum(1 for r in rows if pred(r)) / n, 1) if n else 0.0

    return {
        "bucket_count": n,
        "object_count": total_objects,
        "total_bytes": total_bytes,
        "regions": sorted({r["region"] for r in rows if r["region"]}),
        "coverage": {
            "versioning": cov(lambda r: r["versioning"] == "Enabled"),
            "encryption": cov(lambda r: r["encryption_type"] not in (None, "None", "Unknown")),
            "object_lock": cov(lambda r: r["object_lock"] == "Enabled"),
            "replication": cov(lambda r: bool(r["replication"])),
            "lifecycle": cov(lambda r: (r["lifecycle_rules"] or 0) > 0),
            "logging": cov(lambda r: bool(r["logging_enabled"])),
            "public_blocked": cov(lambda r: r["public_access"] == "Blocked"),
        },
        "risk": {
            lvl: sum(1 for r in rows if r["risk_level"] == lvl)
            for lvl in ("CRITICAL", "HIGH", "MEDIUM", "LOW")
        },
        "refreshed_at": max((r["refreshed_at"] or "" for r in rows), default=None),
    }

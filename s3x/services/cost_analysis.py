"""S3 cost estimation engine.

All numbers are ESTIMATES derived from the user-editable pricing file
(config/pricing.json); the UI labels them accordingly. The engine estimates
storage cost from cached bucket metrics or inventory data, models lifecycle
transitions, retrieval and transfer costs, and produces savings
recommendations.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..config import get_config
from ..database.database import Database
from .discovery import list_cached_buckets

log = logging.getLogger("s3x.cost")

GB = 1024 ** 3
_pricing_cache: dict | None = None
_pricing_mtime: float | None = None


def load_pricing() -> dict:
    global _pricing_cache, _pricing_mtime
    path = Path(get_config().pricing_path)
    try:
        mtime = path.stat().st_mtime
        if _pricing_cache is None or mtime != _pricing_mtime:
            _pricing_cache = json.loads(path.read_text())
            _pricing_mtime = mtime
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Pricing file unavailable (%s); using empty model", exc)
        return {"storage_gb_month": {}, "currency": "USD", "as_of": "unknown"}
    return _pricing_cache


def storage_class_rate(pricing: dict, storage_class: str) -> float:
    rates = pricing.get("storage_gb_month", {})
    return rates.get(storage_class, rates.get("OTHER", 0.023))


def estimate_bucket_storage_cost(by_class: dict[str, int], pricing: dict | None = None) -> dict:
    pricing = pricing or load_pricing()
    lines = []
    total = 0.0
    for cls, size in sorted(by_class.items(), key=lambda kv: -kv[1]):
        rate = storage_class_rate(pricing, cls)
        cost = (size / GB) * rate
        total += cost
        lines.append({"storage_class": cls, "bytes": size, "gb": round(size / GB, 3),
                      "rate_gb_month": rate, "monthly_cost": round(cost, 2)})
    return {"lines": lines, "monthly_total": round(total, 2),
            "currency": pricing.get("currency", "USD")}


def account_cost_overview(db: Database, profile: str | None) -> dict:
    """Estimate from cached bucket metrics (CloudWatch daily storage data)."""
    pricing = load_pricing()
    rows = list_cached_buckets(db, profile or "__default__")
    buckets = []
    by_class_total: dict[str, int] = {}
    total = 0.0
    for r in rows:
        size = r.get("total_bytes") or 0
        # cache rows keep only aggregate size; assume STANDARD when class split unknown
        by_class = {"STANDARD": size}
        est = estimate_bucket_storage_cost(by_class, pricing)
        total += est["monthly_total"]
        for cls, b in by_class.items():
            by_class_total[cls] = by_class_total.get(cls, 0) + b
        buckets.append({"bucket": r["name"], "region": r["region"], "bytes": size,
                        "objects": r.get("object_count") or 0,
                        "monthly_cost": est["monthly_total"],
                        "lifecycle_rules": r.get("lifecycle_rules") or 0})
    buckets.sort(key=lambda b: -b["monthly_cost"])
    return {
        "estimate": True,
        "pricing_as_of": pricing.get("as_of"),
        "currency": pricing.get("currency", "USD"),
        "monthly_total": round(total, 2),
        "by_class": estimate_bucket_storage_cost(by_class_total, pricing),
        "buckets": buckets,
        "recommendations": recommendations(db, profile, buckets, pricing),
        "note": "Storage-only estimate from CloudWatch metrics; request, transfer and "
                "retrieval costs depend on workload and are modeled in the simulator below.",
    }


def inventory_cost_analysis(db: Database, run_id: str) -> dict:
    """Cost model from an actual inventory run (per-storage-class accuracy)."""
    pricing = load_pricing()
    rows = db.query(
        "SELECT storage_class, COUNT(*) n, COALESCE(SUM(size),0) bytes FROM inventory_objects "
        "WHERE run_id=? AND is_delete_marker=0 GROUP BY storage_class", (run_id,))
    by_class = {r["storage_class"] or "STANDARD": r["bytes"] for r in rows}
    current = estimate_bucket_storage_cost(by_class, pricing)

    # simulate: move objects >90d old from STANDARD to STANDARD_IA, >1y to GLACIER
    old_ia = db.query_one(
        "SELECT COALESCE(SUM(size),0) b, COUNT(*) n FROM inventory_objects WHERE run_id=? AND "
        "is_delete_marker=0 AND storage_class='STANDARD' AND last_modified < datetime('now','-90 days') "
        "AND last_modified >= datetime('now','-365 days') AND size >= 131072", (run_id,))
    old_gl = db.query_one(
        "SELECT COALESCE(SUM(size),0) b, COUNT(*) n FROM inventory_objects WHERE run_id=? AND "
        "is_delete_marker=0 AND storage_class='STANDARD' AND last_modified < datetime('now','-365 days')",
        (run_id,))
    noncurrent = db.query_one(
        "SELECT COALESCE(SUM(size),0) b, COUNT(*) n FROM inventory_objects WHERE run_id=? AND "
        "is_latest=0 AND is_delete_marker=0", (run_id,))

    std_rate = storage_class_rate(pricing, "STANDARD")
    ia_rate = storage_class_rate(pricing, "STANDARD_IA")
    gl_rate = storage_class_rate(pricing, "GLACIER")
    savings = []
    if old_ia and old_ia["b"]:
        monthly = (old_ia["b"] / GB) * (std_rate - ia_rate)
        transition_cost = (old_ia["n"] / 1000) * pricing.get("requests_per_1000", {}).get(
            "LIFECYCLE_TRANSITION", {}).get("STANDARD_IA", 0.01)
        savings.append({
            "action": "Transition 90d+ STANDARD objects (≥128KB) to STANDARD_IA",
            "objects": old_ia["n"], "bytes": old_ia["b"],
            "monthly_saving": round(monthly, 2),
            "one_time_transition_cost": round(transition_cost, 2)})
    if old_gl and old_gl["b"]:
        monthly = (old_gl["b"] / GB) * (std_rate - gl_rate)
        transition_cost = (old_gl["n"] / 1000) * pricing.get("requests_per_1000", {}).get(
            "LIFECYCLE_TRANSITION", {}).get("GLACIER", 0.03)
        savings.append({
            "action": "Transition 1y+ STANDARD objects to GLACIER",
            "objects": old_gl["n"], "bytes": old_gl["b"],
            "monthly_saving": round(monthly, 2),
            "one_time_transition_cost": round(transition_cost, 2)})
    if noncurrent and noncurrent["b"]:
        monthly = (noncurrent["b"] / GB) * std_rate
        savings.append({
            "action": "Expire noncurrent versions (currently stored at full rate)",
            "objects": noncurrent["n"], "bytes": noncurrent["b"],
            "monthly_saving": round(monthly, 2), "one_time_transition_cost": 0.0})

    return {"estimate": True, "current": current, "savings": savings,
            "potential_monthly_saving": round(sum(s["monthly_saving"] for s in savings), 2),
            "currency": pricing.get("currency", "USD"),
            "pricing_as_of": pricing.get("as_of")}


def estimate_restore_cost(storage_class: str, total_bytes: int, object_count: int,
                          tier: str = "Standard") -> dict:
    pricing = load_pricing()
    per_gb = pricing.get("retrieval_per_gb", {}).get(storage_class, 0)
    if isinstance(per_gb, dict):
        per_gb = per_gb.get(tier, 0)
    per_req = pricing.get("restore_requests_per_1000", {}).get(storage_class, 0)
    if isinstance(per_req, dict):
        per_req = per_req.get(tier, 0)
    cost = (total_bytes / GB) * per_gb + (object_count / 1000) * per_req
    return {"estimate": True, "cost": round(cost, 2),
            "currency": pricing.get("currency", "USD"), "tier": tier}


def estimate_transfer_cost(total_bytes: int, cross_region: bool) -> dict:
    pricing = load_pricing()
    rate = pricing.get("data_transfer_per_gb", {}).get(
        "cross_region" if cross_region else "same_region", 0)
    return {"estimate": True, "cost": round((total_bytes / GB) * rate, 2),
            "currency": pricing.get("currency", "USD")}


def recommendations(db: Database, profile: str | None, buckets: list[dict],
                    pricing: dict) -> list[dict]:
    recs = []
    no_lc = [b for b in buckets if not b["lifecycle_rules"] and (b["bytes"] or 0) > 10 * GB]
    if no_lc:
        recs.append({
            "title": f"{len(no_lc)} large bucket(s) have no lifecycle rules",
            "detail": "Buckets over 10 GB with no lifecycle policy never tier or expire data. "
                      "Adding transition rules typically reduces storage cost 40–80% for cold data.",
            "buckets": [b["bucket"] for b in no_lc[:10]],
        })
    big = [b for b in buckets[:3] if b["monthly_cost"] > 10]
    if big:
        recs.append({
            "title": "Top spend is concentrated",
            "detail": f"The top {len(big)} bucket(s) account for the bulk of storage spend — run an "
                      "inventory scan on them for object-level savings analysis.",
            "buckets": [b["bucket"] for b in big],
        })
    return recs

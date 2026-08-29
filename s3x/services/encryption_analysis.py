"""Encryption Center analysis: bucket coverage, KMS key distribution,
object-level compliance from inventory data, and safe re-encryption planning."""

from __future__ import annotations

from ..database.database import Database
from .discovery import list_cached_buckets


def account_encryption_overview(db: Database, profile: str | None) -> dict:
    rows = list_cached_buckets(db, profile or "__default__")
    dist: dict[str, int] = {}
    kms_keys: dict[str, int] = {}
    non_compliant = []
    for r in rows:
        enc = r.get("encryption_type") or "None"
        dist[enc] = dist.get(enc, 0) + 1
        if r.get("kms_key"):
            kms_keys[r["kms_key"]] = kms_keys.get(r["kms_key"], 0) + 1
        if enc in ("None", "Unknown"):
            non_compliant.append({"bucket": r["name"], "region": r["region"],
                                  "encryption": enc,
                                  "reason": ("Configuration unreadable (permission)"
                                             if enc == "Unknown" else
                                             "No default encryption configuration")})
    n = len(rows)
    encrypted = sum(v for k, v in dist.items() if k not in ("None", "Unknown"))
    return {
        "bucket_count": n,
        "coverage_pct": round(100.0 * encrypted / n, 1) if n else 0.0,
        "distribution": dist,
        "kms_key_distribution": [{"key": k, "buckets": v}
                                 for k, v in sorted(kms_keys.items(), key=lambda kv: -kv[1])],
        "non_compliant_buckets": non_compliant,
        "sse_kms_buckets": sum(1 for r in rows
                               if (r.get("encryption_type") or "").startswith("aws:kms")),
        "sse_s3_buckets": dist.get("AES256", 0),
    }


def object_encryption_report(db: Database, run_id: str) -> dict:
    """Object-level compliance requires HeadObject data which inventory
    listings don't include; this reports what listing data can prove and what
    needs a deeper scan."""
    total = db.scalar(
        "SELECT COUNT(*) FROM inventory_objects WHERE run_id=? AND is_delete_marker=0", (run_id,))
    return {
        "total_objects": total or 0,
        "note": "ListObjects does not expose per-object encryption. Use 'Verify sample' on the "
                "Encryption page (HeadObject sampling) or an AWS S3 Inventory report with the "
                "EncryptionStatus field for full object-level compliance.",
    }


def reencryption_plan(db: Database, run_id: str, bucket: str, target: str,
                      kms_key: str | None) -> dict:
    """Plan (dry-run) for re-encrypting a bucket's current objects in place via
    self-copy. Execution goes through the transfer engine as explicit jobs."""
    stats = db.query_one(
        "SELECT COUNT(*) n, COALESCE(SUM(size),0) b FROM inventory_objects "
        "WHERE run_id=? AND bucket=? AND is_latest=1 AND is_delete_marker=0",
        (run_id, bucket))
    archived = db.query_one(
        "SELECT COUNT(*) n FROM inventory_objects WHERE run_id=? AND bucket=? AND is_latest=1 "
        "AND is_delete_marker=0 AND storage_class IN ('GLACIER','DEEP_ARCHIVE')",
        (run_id, bucket))
    return {
        "bucket": bucket,
        "target_encryption": target,
        "kms_key": kms_key,
        "objects": stats["n"] if stats else 0,
        "bytes": stats["b"] if stats else 0,
        "archived_objects_requiring_restore": archived["n"] if archived else 0,
        "warnings": [
            "Re-encryption rewrites every object (self-copy); versioned buckets will keep the old "
            "ciphertext as a noncurrent version until expired.",
            "Objects in GLACIER/DEEP_ARCHIVE must be restored before they can be copied.",
            "KMS-encrypted copies incur KMS request charges.",
        ],
        "dry_run": True,
    }

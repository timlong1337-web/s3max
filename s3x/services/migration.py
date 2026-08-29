"""Migration planner: SOURCE → FILTER → TRANSFORM → DESTINATION → VERIFY → REPORT.

A migration plan enumerates source objects (streaming), applies filters
(prefix, regex, size, date, storage class), maps keys (prefix rewrite),
and materializes transfer items for the transfer engine. Incremental mode
skips destination objects that already match by size/ETag.
"""

from __future__ import annotations

import fnmatch
import logging
import re
from typing import Iterator

from ..aws import objects as aws_objects
from ..aws.session import SessionManager
from ..database.database import Database
from . import transfer as transfer_svc
from .jobs import JobContext

log = logging.getLogger("s3x.migration")


def _match_filters(obj: dict, spec: dict) -> bool:
    key = obj["key"]
    if spec.get("regex"):
        try:
            if not re.search(spec["regex"], key):
                return False
        except re.error:
            return False
    if spec.get("wildcard") and not fnmatch.fnmatch(key, spec["wildcard"]):
        return False
    if spec.get("min_size") is not None and obj["size"] < int(spec["min_size"]):
        return False
    if spec.get("max_size") is not None and obj["size"] > int(spec["max_size"]):
        return False
    if spec.get("modified_after") and (obj["last_modified"] or "") < spec["modified_after"]:
        return False
    if spec.get("modified_before") and (obj["last_modified"] or "") > spec["modified_before"]:
        return False
    if spec.get("storage_classes") and obj["storage_class"] not in spec["storage_classes"]:
        return False
    return True


def _map_key(key: str, spec: dict) -> str:
    src_prefix = spec.get("src_prefix", "")
    dst_prefix = spec.get("dst_prefix", "")
    if src_prefix and key.startswith(src_prefix):
        return dst_prefix + key[len(src_prefix):]
    return dst_prefix + key


def iter_migration_items(sm: SessionManager, spec: dict,
                         profile: str | None = None) -> Iterator[dict]:
    for obj in aws_objects.iter_objects(sm, spec["src_bucket"], spec.get("src_prefix", ""),
                                        profile=profile):
        if not _match_filters(obj, spec):
            continue
        yield {
            "src_bucket": spec["src_bucket"], "src_key": obj["key"],
            "dst_bucket": spec["dst_bucket"], "dst_key": _map_key(obj["key"], spec),
            "size": obj["size"], "etag": obj["etag"],
        }


def preview_migration(sm: SessionManager, spec: dict, profile: str | None = None,
                      sample: int = 25, max_scan: int = 5000) -> dict:
    """Dry-run preview: sample of mapped items + running totals (bounded scan)."""
    items, total_bytes, count, truncated = [], 0, 0, False
    for it in iter_migration_items(sm, spec, profile):
        count += 1
        total_bytes += it["size"]
        if len(items) < sample:
            items.append(it)
        if count >= max_scan:
            truncated = True
            break
    return {"sample": items, "scanned": count, "bytes": total_bytes,
            "truncated": truncated, "dry_run": True,
            "note": ("Preview scan capped; full enumeration happens when the migration runs."
                     if truncated else "Full source enumeration completed in preview.")}


def run_migration_job(sm: SessionManager, db: Database, ctx: JobContext) -> dict:
    """Job handler body: enumerate → (incremental) diff → transfer → verify."""
    spec = ctx.params.get("spec", {})
    profile = ctx.params.get("profile")
    incremental = bool(spec.get("incremental"))
    verify = spec.get("verify", True)

    # Phase 1: enumerate (only if items were not persisted by a previous run)
    existing = transfer_svc.item_stats(db, ctx.job_id)
    if existing["total"] == 0:
        ctx.progress(text="Enumerating source objects…")
        batch: list[dict] = []
        enumerated = 0
        skipped = 0
        for it in iter_migration_items(sm, spec, profile):
            if incremental and _dest_matches(sm, it, profile):
                skipped += 1
                continue
            batch.append(it)
            enumerated += 1
            if len(batch) >= 500:
                transfer_svc.add_items(db, ctx.job_id, batch)
                batch.clear()
                ctx.checkpoint()
                ctx.progress(text=f"Enumerated {enumerated:,} objects "
                                  f"({skipped:,} up-to-date skipped)")
        if batch:
            transfer_svc.add_items(db, ctx.job_id, batch)
        ctx.event(f"Enumeration complete: {enumerated:,} to copy, {skipped:,} skipped")

    # Phase 2: transfer
    engine = transfer_svc.TransferEngine(sm, db, profile)
    stats = engine.run_job(ctx, verify=verify)

    # Phase 3: report
    return {
        "spec": {k: v for k, v in spec.items() if k != "credentials"},
        "copied": stats["done"], "failed": stats["failed"],
        "bytes": stats["done_bytes"], "retries": stats["retries"],
        "checksum_errors": stats["checksum_errors"],
    }


def _dest_matches(sm: SessionManager, item: dict, profile: str | None) -> bool:
    head = aws_objects.head_object(sm, item["dst_bucket"], item["dst_key"], profile=profile)
    if not head.ok:
        return False
    if head.data["size"] != item["size"]:
        return False
    if item.get("etag") and head.data.get("etag"):
        return head.data["etag"] == item["etag"]
    return True

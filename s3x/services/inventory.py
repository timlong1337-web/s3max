"""Local inventory engine.

Streams ListObjectsV2 / ListObjectVersions pages straight into SQLite in
bounded batches — nothing is held in RAM beyond one page — and supports
querying/aggregating the stored inventory for analytics, search and exports.
"""

from __future__ import annotations

import logging
from typing import Any

from ..aws import objects as aws_objects
from ..aws import versions as aws_versions
from ..aws.session import SessionManager
from ..config import get_config
from ..database.database import Database
from ..database.models import new_id
from .jobs import JobContext

log = logging.getLogger("s3x.inventory")


def start_inventory_run(db: Database, profile: str | None, bucket: str,
                        prefix: str = "", include_versions: bool = False) -> str:
    run_id = new_id("inv")
    db.execute(
        "INSERT INTO inventory_runs(id, profile, bucket, prefix, include_versions) VALUES(?,?,?,?,?)",
        (run_id, profile or "__default__", bucket, prefix, int(include_versions)))
    return run_id


def scan_bucket(sm: SessionManager, db: Database, run_id: str,
                ctx: JobContext | None = None) -> dict:
    """Execute an inventory run (created via start_inventory_run)."""
    cfg = get_config()
    run = db.query_one("SELECT * FROM inventory_runs WHERE id=?", (run_id,))
    if not run:
        raise ValueError(f"Unknown inventory run {run_id}")
    bucket, prefix = run["bucket"], run["prefix"] or ""
    include_versions = bool(run["include_versions"])
    profile = None if run["profile"] == "__default__" else run["profile"]

    batch: list[tuple] = []
    stats = {"objects": 0, "bytes": 0, "versions": 0, "delete_markers": 0}

    def _flush():
        if not batch:
            return
        db.executemany(
            "INSERT OR REPLACE INTO inventory_objects(run_id, bucket, key, version_id, is_latest, "
            "is_delete_marker, size, etag, storage_class, last_modified, owner, checksum_algorithm) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", batch)
        batch.clear()

    try:
        if include_versions:
            source = aws_versions.iter_versions(sm, bucket, prefix,
                                                page_size=cfg.inventory_page_size, profile=profile)
            for v in source:
                batch.append((run_id, bucket, v["key"], v["version_id"] or "",
                              int(v["is_latest"]), int(v["delete_marker"]), v["size"],
                              v["etag"], v["storage_class"], v["last_modified"], None, None))
                stats["versions"] += 1
                if v["delete_marker"]:
                    stats["delete_markers"] += 1
                elif v["is_latest"]:
                    stats["objects"] += 1
                    stats["bytes"] += v["size"]
                if len(batch) >= cfg.inventory_batch_insert:
                    _flush()
                    _tick(db, run_id, stats, ctx)
                if stats["versions"] >= cfg.inventory_max_objects:
                    break
        else:
            source = aws_objects.iter_objects(sm, bucket, prefix,
                                              page_size=cfg.inventory_page_size, profile=profile,
                                              max_objects=cfg.inventory_max_objects)
            for o in source:
                batch.append((run_id, bucket, o["key"], "", 1, 0, o["size"], o["etag"],
                              o["storage_class"], o["last_modified"], o.get("owner"),
                              o.get("checksum_algorithm")))
                stats["objects"] += 1
                stats["bytes"] += o["size"]
                if len(batch) >= cfg.inventory_batch_insert:
                    _flush()
                    _tick(db, run_id, stats, ctx)
        _flush()
        db.execute(
            "UPDATE inventory_runs SET status='completed', object_count=?, total_bytes=?, "
            "version_count=?, delete_markers=?, finished_at=datetime('now') WHERE id=?",
            (stats["objects"], stats["bytes"], stats["versions"], stats["delete_markers"], run_id))
        return stats
    except Exception as exc:
        _flush()
        db.execute(
            "UPDATE inventory_runs SET status='failed', error=?, object_count=?, total_bytes=?, "
            "version_count=?, delete_markers=?, finished_at=datetime('now') WHERE id=?",
            (f"{type(exc).__name__}: {exc}", stats["objects"], stats["bytes"],
             stats["versions"], stats["delete_markers"], run_id))
        raise


def _tick(db: Database, run_id: str, stats: dict, ctx: JobContext | None) -> None:
    db.execute("UPDATE inventory_runs SET object_count=?, total_bytes=?, version_count=?, "
               "delete_markers=? WHERE id=?",
               (stats["objects"], stats["bytes"], stats["versions"], stats["delete_markers"], run_id))
    if ctx:
        ctx.checkpoint()
        ctx.progress(text=f"{stats['objects']:,} objects / {stats['bytes']:,} bytes",
                     done_items=stats["objects"], done_bytes=stats["bytes"])


def list_runs(db: Database, profile: str | None = None, bucket: str | None = None,
              limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM inventory_runs WHERE 1=1"
    params: list[Any] = []
    if profile is not None:
        sql += " AND profile=?"
        params.append(profile or "__default__")
    if bucket:
        sql += " AND bucket=?"
        params.append(bucket)
    sql += " ORDER BY started_at DESC LIMIT ?"
    params.append(limit)
    return db.query(sql, params)


def delete_run(db: Database, run_id: str) -> None:
    db.execute("DELETE FROM inventory_objects WHERE run_id=?", (run_id,))
    db.execute("DELETE FROM inventory_runs WHERE id=?", (run_id,))


def query_objects(db: Database, run_id: str, q: str | None = None,
                  prefix: str | None = None, storage_class: str | None = None,
                  min_size: int | None = None, max_size: int | None = None,
                  modified_after: str | None = None, modified_before: str | None = None,
                  delete_markers: bool | None = None,
                  sort: str = "key", order: str = "asc",
                  limit: int = 100, offset: int = 0) -> dict:
    where = "WHERE run_id=?"
    params: list[Any] = [run_id]
    if q:
        where += " AND key LIKE ?"
        params.append(f"%{q}%")
    if prefix:
        where += " AND key LIKE ?"
        params.append(f"{prefix}%")
    if storage_class:
        where += " AND storage_class=?"
        params.append(storage_class)
    if min_size is not None:
        where += " AND size>=?"
        params.append(min_size)
    if max_size is not None:
        where += " AND size<=?"
        params.append(max_size)
    if modified_after:
        where += " AND last_modified>=?"
        params.append(modified_after)
    if modified_before:
        where += " AND last_modified<=?"
        params.append(modified_before)
    if delete_markers is not None:
        where += " AND is_delete_marker=?"
        params.append(int(delete_markers))
    sort_col = {"key": "key", "size": "size", "modified": "last_modified",
                "class": "storage_class"}.get(sort, "key")
    direction = "DESC" if order == "desc" else "ASC"
    total = db.scalar(f"SELECT COUNT(*) FROM inventory_objects {where}", params)
    rows = db.query(
        f"SELECT * FROM inventory_objects {where} ORDER BY {sort_col} {direction} LIMIT ? OFFSET ?",
        params + [limit, offset])
    return {"total": total, "items": rows, "limit": limit, "offset": offset}


def analytics(db: Database, run_id: str) -> dict:
    """Aggregates for storage-analytics charts, computed in SQL."""
    by_class = db.query(
        "SELECT storage_class, COUNT(*) n, COALESCE(SUM(size),0) bytes FROM inventory_objects "
        "WHERE run_id=? AND is_delete_marker=0 GROUP BY storage_class ORDER BY bytes DESC", (run_id,))
    largest = db.query(
        "SELECT key, size, storage_class, last_modified FROM inventory_objects "
        "WHERE run_id=? AND is_delete_marker=0 ORDER BY size DESC LIMIT 20", (run_id,))
    age = db.query(
        "SELECT CASE "
        " WHEN last_modified >= datetime('now','-30 days') THEN '0-30d'"
        " WHEN last_modified >= datetime('now','-90 days') THEN '30-90d'"
        " WHEN last_modified >= datetime('now','-365 days') THEN '90-365d'"
        " WHEN last_modified >= datetime('now','-1095 days') THEN '1-3y'"
        " ELSE '3y+' END AS bucket_age, COUNT(*) n, COALESCE(SUM(size),0) bytes "
        "FROM inventory_objects WHERE run_id=? AND is_delete_marker=0 "
        "GROUP BY bucket_age", (run_id,))
    top_prefixes = db.query(
        "SELECT CASE WHEN instr(key,'/')>0 THEN substr(key,1,instr(key,'/')) ELSE '(root)' END pfx, "
        "COUNT(*) n, COALESCE(SUM(size),0) bytes FROM inventory_objects "
        "WHERE run_id=? AND is_delete_marker=0 GROUP BY pfx ORDER BY bytes DESC LIMIT 15", (run_id,))
    versions = db.query_one(
        "SELECT COUNT(*) total, SUM(is_delete_marker) markers, "
        "SUM(CASE WHEN is_latest=0 AND is_delete_marker=0 THEN size ELSE 0 END) old_bytes, "
        "SUM(CASE WHEN is_latest=0 AND is_delete_marker=0 THEN 1 ELSE 0 END) old_count "
        "FROM inventory_objects WHERE run_id=?", (run_id,))
    return {"by_class": by_class, "largest": largest, "age": age,
            "top_prefixes": top_prefixes, "versions": versions}

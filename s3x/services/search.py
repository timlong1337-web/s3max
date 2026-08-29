"""Global search across buckets, cached inventory objects, findings, jobs,
reports, and recovery plans. Results carry direct links into the UI."""

from __future__ import annotations

from ..database.database import Database


def global_search(db: Database, profile: str | None, q: str, limit: int = 12) -> dict:
    key = profile or "__default__"
    like = f"%{q}%"
    results: list[dict] = []

    for r in db.query(
            "SELECT name, region, risk_level FROM buckets_cache WHERE profile=? AND "
            "(name LIKE ? OR tags_json LIKE ?) LIMIT ?", (key, like, like, limit)):
        results.append({"type": "bucket", "title": r["name"],
                        "subtitle": f"{r['region'] or '?'} · risk {r['risk_level'] or '-'}",
                        "url": f"/bucket/{r['name']}"})

    for r in db.query(
            "SELECT io.bucket, io.key, io.size, io.run_id FROM inventory_objects io "
            "JOIN inventory_runs ir ON ir.id = io.run_id "
            "WHERE ir.profile=? AND io.key LIKE ? AND io.is_delete_marker=0 "
            "ORDER BY io.last_modified DESC LIMIT ?", (key, like, limit)):
        results.append({"type": "object", "title": r["key"],
                        "subtitle": f"{r['bucket']} · {r['size']:,} B (inventory)",
                        "url": f"/object?bucket={r['bucket']}&key={r['key']}"})

    for r in db.query(
            "SELECT f.id, f.title, f.severity, f.resource, f.scan_id FROM findings f "
            "WHERE (f.profile=? OR ? IS NULL) AND (f.title LIKE ? OR f.resource LIKE ? "
            "OR f.rule_id LIKE ?) ORDER BY f.created_at DESC LIMIT ?",
            (key, key, like, like, like, limit)):
        results.append({"type": "finding", "title": f"[{r['severity']}] {r['title']}",
                        "subtitle": r["resource"],
                        "url": f"/security?scan={r['scan_id']}&q={r['resource']}"})

    for r in db.query(
            "SELECT id, kind, title, status FROM jobs WHERE title LIKE ? OR id LIKE ? "
            "ORDER BY created_at DESC LIMIT ?", (like, like, limit)):
        results.append({"type": "job", "title": r["title"],
                        "subtitle": f"{r['kind']} · {r['status']}",
                        "url": f"/jobs?job={r['id']}"})

    for r in db.query(
            "SELECT id, title, kind FROM reports WHERE title LIKE ? "
            "ORDER BY created_at DESC LIMIT ?", (like, limit)):
        results.append({"type": "report", "title": r["title"], "subtitle": r["kind"],
                        "url": f"/reports?report={r['id']}"})

    for r in db.query(
            "SELECT id, bucket, kind, status FROM recovery_plans WHERE profile=? AND "
            "(bucket LIKE ? OR id LIKE ?) LIMIT ?", (key, like, like, limit)):
        results.append({"type": "recovery", "title": f"{r['kind']} — {r['bucket']}",
                        "subtitle": f"{r['status']}", "url": f"/recovery?plan={r['id']}"})

    return {"query": q, "results": results, "count": len(results)}

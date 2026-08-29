"""Recovery Center: plan-first workflows for restoring versions, undeleting
objects, and thawing archived data. A plan is always created, priced, and
conflict-checked before anything executes; execution is a confirmed job."""

from __future__ import annotations

import json
import logging

from ..aws import glacier as aws_glacier
from ..aws import objects as aws_objects
from ..aws import versions as aws_versions
from ..aws.session import SessionManager
from ..database.database import Database
from ..database.models import new_id
from . import cost_analysis
from .jobs import JobContext

log = logging.getLogger("s3x.recovery")

PLAN_KINDS = ("restore_versions", "undelete", "glacier_restore")


def build_plan(sm: SessionManager, db: Database, profile: str | None, bucket: str,
               kind: str, items: list[dict], options: dict | None = None) -> dict:
    """items: [{key, version_id?}] — validated and priced, stored as a draft."""
    if kind not in PLAN_KINDS:
        raise ValueError(f"Unknown recovery kind '{kind}'")
    options = options or {}
    validated, conflicts = [], []
    total_bytes = 0
    for it in items[:10000]:
        key = it.get("key")
        if not key:
            continue
        entry = {"key": key, "version_id": it.get("version_id")}
        if kind == "restore_versions":
            head = aws_objects.head_object(sm, bucket, key, it.get("version_id"), profile)
            if head.ok:
                entry["size"] = head.data["size"]
                total_bytes += head.data["size"]
                if head.data.get("storage_class") in aws_glacier.ARCHIVE_CLASSES:
                    conflicts.append({"key": key, "issue": "Version is archived — restore from "
                                                           "archive first"})
                cur = aws_objects.head_object(sm, bucket, key, profile=profile)
                if cur.ok and cur.data.get("etag") and head.data.get("etag") \
                        and cur.data["etag"] == head.data["etag"]:
                    conflicts.append({"key": key, "issue": "Selected version is already the "
                                                           "current content"})
            else:
                conflicts.append({"key": key, "issue": f"Version not readable: "
                                 f"{head.error.code if head.error else 'unknown'}"})
        elif kind == "undelete":
            if not it.get("version_id"):
                conflicts.append({"key": key, "issue": "Delete-marker version id required"})
            entry["size"] = 0
        elif kind == "glacier_restore":
            head = aws_objects.head_object(sm, bucket, key, it.get("version_id"), profile)
            if head.ok:
                entry["size"] = head.data["size"]
                total_bytes += head.data["size"]
                entry["storage_class"] = head.data.get("storage_class")
                if head.data.get("storage_class") not in aws_glacier.ARCHIVE_CLASSES:
                    conflicts.append({"key": key, "issue": "Object is not in an archive storage "
                                                           "class"})
                restore = aws_glacier.parse_restore_header(head.data.get("restore"))
                if restore["ongoing"]:
                    conflicts.append({"key": key, "issue": "A restore is already in progress"})
                elif restore["restored"]:
                    conflicts.append({"key": key, "issue": "Already restored (copy available "
                                                           f"until {restore['expiry']})"})
            else:
                conflicts.append({"key": key, "issue": "Object not readable"})
        validated.append(entry)

    est_cost = 0.0
    if kind == "glacier_restore":
        tier = options.get("tier", "Standard")
        classes = {e.get("storage_class") for e in validated if e.get("storage_class")}
        for cls in classes:
            cls_items = [e for e in validated if e.get("storage_class") == cls]
            est = cost_analysis.estimate_restore_cost(
                cls, sum(e.get("size", 0) for e in cls_items), len(cls_items), tier)
            est_cost += est["cost"]

    plan_id = new_id("rcp")
    db.execute(
        "INSERT INTO recovery_plans(id, profile, bucket, kind, items_json, item_count, "
        "total_bytes, est_cost, conflicts_json) VALUES(?,?,?,?,?,?,?,?,?)",
        (plan_id, profile or "__default__", bucket, kind,
         json.dumps({"items": validated, "options": options}), len(validated),
         total_bytes, est_cost, json.dumps(conflicts)))
    return {
        "plan_id": plan_id, "bucket": bucket, "kind": kind,
        "items_selected": len(validated), "total_bytes": total_bytes,
        "estimated_cost": round(est_cost, 2), "cost_is_estimate": True,
        "conflicts": conflicts, "status": "draft",
        "requires_confirmation": True,
    }


def get_plan(db: Database, plan_id: str) -> dict | None:
    row = db.query_one("SELECT * FROM recovery_plans WHERE id=?", (plan_id,))
    if row:
        payload = json.loads(row.pop("items_json") or "{}")
        row["items"] = payload.get("items", [])
        row["options"] = payload.get("options", {})
        row["conflicts"] = json.loads(row.pop("conflicts_json") or "[]")
    return row


def list_plans(db: Database, profile: str | None, limit: int = 50) -> list[dict]:
    rows = db.query(
        "SELECT id, profile, bucket, kind, status, item_count, total_bytes, est_cost, job_id, "
        "created_at, executed_at FROM recovery_plans WHERE profile=? ORDER BY created_at DESC LIMIT ?",
        (profile or "__default__", limit))
    return rows


def execute_plan_job(sm: SessionManager, db: Database, ctx: JobContext) -> dict:
    """Job handler: execute a confirmed recovery plan item by item."""
    plan_id = ctx.params["plan_id"]
    plan = get_plan(db, plan_id)
    if not plan:
        raise ValueError(f"Recovery plan {plan_id} not found")
    profile = None if plan["profile"] == "__default__" else plan["profile"]
    bucket, kind = plan["bucket"], plan["kind"]
    options = plan.get("options", {})
    items = plan["items"]
    db.execute("UPDATE recovery_plans SET status='executing', job_id=? WHERE id=?",
               (ctx.job_id, plan_id))

    done, failed, errors = 0, 0, []
    for i, it in enumerate(items):
        ctx.checkpoint()
        key, version = it["key"], it.get("version_id")
        if kind == "restore_versions":
            res = aws_versions.restore_version_as_current(sm, bucket, key, version, profile)
        elif kind == "undelete":
            res = aws_versions.remove_delete_marker(sm, bucket, key, version, profile)
        else:  # glacier_restore
            res = aws_glacier.restore_object(
                sm, bucket, key, days=int(options.get("days", 7)),
                tier=options.get("tier", "Standard"), version_id=version, profile=profile)
        if res.ok:
            done += 1
        else:
            failed += 1
            code = res.error.code if res.error else "unknown"
            if code == "RestoreAlreadyInProgress":
                done += 1
                failed -= 1
            else:
                errors.append({"key": key, "error": code})
                ctx.event(f"{key}: {code}", "WARNING")
        ctx.progress(fraction=(i + 1) / max(len(items), 1),
                     done_items=done, failed_items=failed,
                     text=f"{done} recovered / {failed} failed")
    db.execute("UPDATE recovery_plans SET status=?, executed_at=datetime('now') WHERE id=?",
               ("completed" if failed == 0 else "completed_with_errors", plan_id))
    return {"plan_id": plan_id, "kind": kind, "done": done, "failed": failed,
            "errors": errors[:50]}

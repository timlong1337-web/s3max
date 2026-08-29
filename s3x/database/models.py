"""Typed helpers over the raw SQLite tables.

These are deliberately thin: services own the business logic, this module
owns the SQL so table shapes stay in one place.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .database import Database


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------- jobs ------

class JobStore:
    def __init__(self, db: Database):
        self.db = db

    def create(self, kind: str, title: str, profile: str | None,
               params: dict | None = None, job_id: str | None = None) -> str:
        job_id = job_id or new_id("job")
        self.db.execute(
            "INSERT INTO jobs(id, kind, title, status, profile, params_json) VALUES(?,?,?,?,?,?)",
            (job_id, kind, title, "queued", profile, json.dumps(params or {})),
        )
        return job_id

    def get(self, job_id: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if row:
            row["params"] = json.loads(row.pop("params_json") or "{}")
            row["result"] = json.loads(row.pop("result_json") or "null")
        return row

    def list(self, status: str | None = None, kind: str | None = None,
             limit: int = 100, offset: int = 0) -> list[dict]:
        sql = "SELECT * FROM jobs WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND status=?"
            params.append(status)
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        rows = self.db.query(sql, params)
        for row in rows:
            row["params"] = json.loads(row.pop("params_json") or "{}")
            row["result"] = json.loads(row.pop("result_json") or "null")
        return rows

    def counts(self) -> dict[str, int]:
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")
        return {r["status"]: r["n"] for r in rows}

    def set_status(self, job_id: str, status: str, error: str | None = None) -> None:
        stamps = ""
        if status == "running":
            stamps = ", started_at=datetime('now')"
        elif status in ("completed", "failed", "cancelled"):
            stamps = ", finished_at=datetime('now')"
        self.db.execute(
            f"UPDATE jobs SET status=?, error=COALESCE(?, error){stamps} WHERE id=?",
            (status, error, job_id),
        )

    def update_progress(self, job_id: str, progress: float | None = None,
                        text: str | None = None, total_items: int | None = None,
                        done_items: int | None = None, failed_items: int | None = None,
                        total_bytes: int | None = None, done_bytes: int | None = None) -> None:
        sets, params = [], []
        for col, val in (("progress", progress), ("progress_text", text),
                         ("total_items", total_items), ("done_items", done_items),
                         ("failed_items", failed_items), ("total_bytes", total_bytes),
                         ("done_bytes", done_bytes)):
            if val is not None:
                sets.append(f"{col}=?")
                params.append(val)
        if not sets:
            return
        params.append(job_id)
        self.db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", params)

    def set_result(self, job_id: str, result: Any) -> None:
        self.db.execute("UPDATE jobs SET result_json=? WHERE id=?", (json.dumps(result), job_id))

    def add_event(self, job_id: str, message: str, level: str = "INFO") -> None:
        self.db.execute("INSERT INTO job_events(job_id, level, message) VALUES(?,?,?)",
                        (job_id, level, message))

    def events(self, job_id: str, after_id: int = 0, limit: int = 200) -> list[dict]:
        return self.db.query(
            "SELECT * FROM job_events WHERE job_id=? AND id>? ORDER BY id LIMIT ?",
            (job_id, after_id, limit))

    def delete(self, job_id: str) -> None:
        self.db.execute("DELETE FROM job_events WHERE job_id=?", (job_id,))
        self.db.execute("DELETE FROM transfer_items WHERE job_id=?", (job_id,))
        self.db.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    def mark_interrupted_running_jobs(self) -> int:
        """Called on startup: jobs left 'running' by a dead process become 'paused'
        so they can be resumed explicitly."""
        cur = self.db.execute(
            "UPDATE jobs SET status='paused', progress_text='Interrupted by application restart' "
            "WHERE status IN ('running','cancelling')")
        return cur.rowcount


# ------------------------------------------------------------ audit log -----

class AuditStore:
    def __init__(self, db: Database):
        self.db = db

    def record(self, operation: str, resource: str = "", result: str = "ok",
               profile: str | None = None, account_id: str | None = None,
               app_user: str = "local", job_id: str | None = None,
               details: dict | None = None) -> str:
        operation_id = new_id("op")
        self.db.execute(
            "INSERT INTO audit_log(app_user, profile, account_id, operation, resource, result, job_id, operation_id, details_json) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (app_user, profile, account_id, operation, resource, result, job_id,
             operation_id, json.dumps(details or {})),
        )
        return operation_id

    def list(self, limit: int = 200, offset: int = 0) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))
        for row in rows:
            row["details"] = json.loads(row.pop("details_json") or "{}")
        return rows


# ------------------------------------------------------------- findings -----

class FindingStore:
    def __init__(self, db: Database):
        self.db = db

    def create_scan(self, profile: str | None, scope: str) -> str:
        scan_id = new_id("scan")
        self.db.execute(
            "INSERT INTO security_scans(id, profile, scope) VALUES(?,?,?)",
            (scan_id, profile, scope))
        return scan_id

    def add_findings(self, scan_id: str, profile: str | None, findings: list[dict]) -> None:
        rows = [
            (new_id("fnd"), scan_id, profile, f["rule_id"], f["severity"], f["confidence"],
             f.get("resource_type", "bucket"), f["resource"], f["title"],
             f.get("description", ""), json.dumps(f.get("evidence", {})),
             f.get("remediation", ""))
            for f in findings
        ]
        self.db.executemany(
            "INSERT INTO findings(id, scan_id, profile, rule_id, severity, confidence, resource_type, "
            "resource, title, description, evidence_json, remediation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            rows)

    def finish_scan(self, scan_id: str, buckets_scanned: int, score: int,
                    status: str = "completed") -> None:
        counts = {r["severity"]: r["n"] for r in self.db.query(
            "SELECT severity, COUNT(*) n FROM findings WHERE scan_id=? GROUP BY severity", (scan_id,))}
        self.db.execute(
            "UPDATE security_scans SET status=?, buckets_scanned=?, critical=?, high=?, medium=?, "
            "low=?, info=?, score=?, finished_at=datetime('now') WHERE id=?",
            (status, buckets_scanned, counts.get("CRITICAL", 0), counts.get("HIGH", 0),
             counts.get("MEDIUM", 0), counts.get("LOW", 0), counts.get("INFO", 0), score, scan_id))

    def latest_scan(self, profile: str | None) -> dict | None:
        if profile:
            return self.db.query_one(
                "SELECT * FROM security_scans WHERE profile IS ? AND status='completed' "
                "ORDER BY started_at DESC LIMIT 1", (profile,))
        return self.db.query_one(
            "SELECT * FROM security_scans WHERE status='completed' ORDER BY started_at DESC LIMIT 1")

    def findings(self, scan_id: str, severity: str | None = None, resource: str | None = None,
                 q: str | None = None, limit: int = 500, offset: int = 0) -> list[dict]:
        sql = "SELECT * FROM findings WHERE scan_id=?"
        params: list[Any] = [scan_id]
        if severity:
            sql += " AND severity=?"
            params.append(severity)
        if resource:
            sql += " AND resource=?"
            params.append(resource)
        if q:
            sql += " AND (title LIKE ? OR resource LIKE ? OR rule_id LIKE ?)"
            like = f"%{q}%"
            params += [like, like, like]
        sql += (" ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 "
                "WHEN 'MEDIUM' THEN 2 WHEN 'LOW' THEN 3 ELSE 4 END, resource LIMIT ? OFFSET ?")
        params += [limit, offset]
        rows = self.db.query(sql, params)
        for row in rows:
            row["evidence"] = json.loads(row.pop("evidence_json") or "{}")
        return rows

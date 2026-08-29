"""SQLite stores + background job engine."""

import time

from s3x.database.models import AuditStore, FindingStore, JobStore
from s3x.services.jobs import JobEngine


def test_settings_roundtrip(db):
    db.set_setting("k", {"a": 1})
    assert db.get_setting("k") == {"a": 1}
    assert db.get_setting("missing", "d") == "d"


def test_job_store_lifecycle(db):
    store = JobStore(db)
    jid = store.create("test", "A job", "p1", {"x": 1})
    job = store.get(jid)
    assert job["status"] == "queued" and job["params"] == {"x": 1}
    store.set_status(jid, "running")
    store.update_progress(jid, progress=0.4, text="working", done_items=4, total_items=10)
    store.set_result(jid, {"ok": True})
    store.set_status(jid, "completed")
    job = store.get(jid)
    assert job["status"] == "completed"
    assert job["progress"] == 0.4
    assert job["result"] == {"ok": True}
    assert job["finished_at"]
    store.add_event(jid, "hello")
    assert store.events(jid)[0]["message"] == "hello"
    store.delete(jid)
    assert store.get(jid) is None


def test_interrupted_jobs_become_paused(db):
    store = JobStore(db)
    jid = store.create("test", "orphan", None)
    store.set_status(jid, "running")
    assert store.mark_interrupted_running_jobs() == 1
    assert store.get(jid)["status"] == "paused"


def test_audit_store(db):
    store = AuditStore(db)
    op_id = store.record("bucket.delete", resource="b", profile="p",
                         details={"n": 3})
    rows = store.list()
    assert rows[0]["operation"] == "bucket.delete"
    assert rows[0]["operation_id"] == op_id
    assert rows[0]["details"] == {"n": 3}


def test_finding_store_scan_flow(db):
    store = FindingStore(db)
    scan = store.create_scan("p", "2 buckets")
    store.add_findings(scan, "p", [
        {"rule_id": "R1", "severity": "CRITICAL", "confidence": "CONFIRMED",
         "resource": "b1", "title": "t1", "evidence": {"e": 1}, "remediation": "fix"},
        {"rule_id": "R2", "severity": "LOW", "confidence": "LIKELY",
         "resource": "b2", "title": "t2"},
    ])
    store.finish_scan(scan, 2, 85)
    latest = store.latest_scan("p")
    assert latest["id"] == scan and latest["critical"] == 1 and latest["score"] == 85
    rows = store.findings(scan)
    assert rows[0]["severity"] == "CRITICAL"  # ordered by severity
    assert store.findings(scan, severity="LOW")[0]["resource"] == "b2"
    assert store.findings(scan, q="t2")[0]["rule_id"] == "R2"


def test_job_engine_runs_and_completes(db):
    engine = JobEngine(db, workers=2)
    results = []
    engine.register("adder", lambda ctx: results.append(ctx.params["n"]) or {"sum": ctx.params["n"]})
    jid = engine.submit("adder", "add", params={"n": 5})
    for _ in range(100):
        job = engine.store.get(jid)
        if job["status"] == "completed":
            break
        time.sleep(0.05)
    assert job["status"] == "completed"
    assert job["result"] == {"sum": 5}
    assert results == [5]
    engine.shutdown()


def test_job_engine_cancellation(db):
    engine = JobEngine(db, workers=1)

    def slow(ctx):
        for _ in range(200):
            ctx.checkpoint()
            time.sleep(0.02)

    engine.register("slow", slow)
    jid = engine.submit("slow", "slow job")
    time.sleep(0.3)
    engine.cancel(jid)
    for _ in range(100):
        job = engine.store.get(jid)
        if job["status"] == "cancelled":
            break
        time.sleep(0.05)
    assert job["status"] == "cancelled"
    engine.shutdown()


def test_job_engine_failure_recorded(db):
    engine = JobEngine(db, workers=1)

    def boom(ctx):
        raise RuntimeError("kaput")

    engine.register("boom", boom)
    jid = engine.submit("boom", "boom job")
    for _ in range(100):
        job = engine.store.get(jid)
        if job["status"] == "failed":
            break
        time.sleep(0.05)
    assert "kaput" in job["error"]
    engine.shutdown()


def test_job_engine_resume(db):
    engine = JobEngine(db, workers=1)
    attempts = []

    def flaky(ctx):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("first failure")
        return {"try": len(attempts)}

    engine.register("flaky", flaky)
    jid = engine.submit("flaky", "flaky")
    for _ in range(100):
        if engine.store.get(jid)["status"] == "failed":
            break
        time.sleep(0.05)
    assert engine.resume(jid)
    for _ in range(100):
        job = engine.store.get(jid)
        if job["status"] == "completed":
            break
        time.sleep(0.05)
    assert job["result"] == {"try": 2}
    engine.shutdown()

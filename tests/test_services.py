"""Inventory engine, security analyzer, migration filters, transfer utils,
reporting/export — with mocked AWS layers."""

import time

from s3x.errors import AwsError, AwsResult
from s3x.services import inventory as inventory_svc
from s3x.services import migration, reporting, security
from s3x.services import transfer as transfer_svc


# ------------------------------------------------------------- inventory ----

def fake_objects(n):
    for i in range(n):
        yield {"key": f"data/file{i:04d}.csv", "size": 100 + i,
               "etag": f"etag{i}", "storage_class": "STANDARD" if i % 2 else "GLACIER",
               "last_modified": "2025-01-01T00:00:00", "owner": None,
               "checksum_algorithm": None}


def test_inventory_scan_streams_to_sqlite(db, fake_sm, monkeypatch):
    monkeypatch.setattr(inventory_svc.aws_objects, "iter_objects",
                        lambda sm, b, p, page_size, profile, max_objects=None: fake_objects(1200))
    run_id = inventory_svc.start_inventory_run(db, None, "bucket-a", "data/")
    stats = inventory_svc.scan_bucket(fake_sm, db, run_id)
    assert stats["objects"] == 1200
    run = db.query_one("SELECT * FROM inventory_runs WHERE id=?", (run_id,))
    assert run["status"] == "completed" and run["object_count"] == 1200

    page = inventory_svc.query_objects(db, run_id, limit=50)
    assert page["total"] == 1200 and len(page["items"]) == 50
    glacier = inventory_svc.query_objects(db, run_id, storage_class="GLACIER")
    assert glacier["total"] == 600
    big = inventory_svc.query_objects(db, run_id, min_size=1000)
    assert big["total"] == 300  # sizes run 100..1299, so >=1000 matches 300

    stats2 = inventory_svc.analytics(db, run_id)
    classes = {r["storage_class"] for r in stats2["by_class"]}
    assert classes == {"STANDARD", "GLACIER"}
    assert len(stats2["largest"]) == 20

    inventory_svc.delete_run(db, run_id)
    assert db.scalar("SELECT COUNT(*) FROM inventory_objects WHERE run_id=?", (run_id,)) == 0


def test_inventory_failure_recorded(db, fake_sm, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("AccessDenied simulation")
        yield  # pragma: no cover
    monkeypatch.setattr(inventory_svc.aws_objects, "iter_objects", broken)
    run_id = inventory_svc.start_inventory_run(db, None, "bucket-a")
    try:
        inventory_svc.scan_bucket(fake_sm, db, run_id)
    except RuntimeError:
        pass
    run = db.query_one("SELECT * FROM inventory_runs WHERE id=?", (run_id,))
    assert run["status"] == "failed" and "AccessDenied" in run["error"]


# -------------------------------------------------------------- security ----

def ok(data=None, unconfigured=False):
    return AwsResult(ok=True, data=data, unconfigured=unconfigured)


def denied():
    return AwsResult(ok=False, error=AwsError("AccessDenied", "no", "permission"))


def test_security_audit_public_bucket(db, fake_sm, monkeypatch):
    bucket = {"name": "pub", "bpa": {"block_public_acls": False, "ignore_public_acls": False,
                                     "block_public_policy": False, "restrict_public_buckets": False},
              "public_access": "Public", "encryption_type": "None", "versioning": "Suspended",
              "logging_enabled": 0, "object_lock": "Disabled", "lifecycle_rules": 0,
              "website_enabled": 1, "replication": 0, "errors": {}}
    monkeypatch.setattr(security.aws_buckets, "get_acl", lambda *a, **k: ok({
        "Grants": [{"Grantee": {"URI": security.ALL_USERS_URI}, "Permission": "READ"}]}))
    monkeypatch.setattr(security.aws_buckets, "get_ownership_controls",
                        lambda *a, **k: ok({"object_ownership": "ObjectWriter"}))
    monkeypatch.setattr(security.aws_policies, "get_bucket_policy", lambda *a, **k: ok({
        "Statement": [{"Sid": "P", "Effect": "Allow", "Principal": "*",
                       "Action": "s3:GetObject", "Resource": "arn:aws:s3:::pub/*"}]}))
    findings = security.audit_bucket(fake_sm, bucket, None, "111122223333")
    ids = {f["rule_id"] for f in findings}
    assert "SEC-PUB-1" in ids          # public policy status
    assert "SEC-ACL-1" in ids          # AllUsers grant
    assert "SEC-BPA-2" in ids          # BPA disabled
    assert "POL-001" in ids            # policy wildcard
    assert "SEC-WEB-1" in ids          # website hosting
    critical = [f for f in findings if f["severity"] == "CRITICAL"]
    assert critical, "expected at least one CRITICAL finding"
    # confirmed public claims only with evidence
    pub = next(f for f in findings if f["rule_id"] == "SEC-PUB-1")
    assert pub["confidence"] == "CONFIRMED"


def test_security_audit_hardened_bucket(db, fake_sm, monkeypatch):
    bucket = {"name": "safe", "bpa": {"block_public_acls": True, "ignore_public_acls": True,
                                      "block_public_policy": True, "restrict_public_buckets": True},
              "public_access": "Blocked", "encryption_type": "aws:kms", "versioning": "Enabled",
              "logging_enabled": 1, "object_lock": "Enabled", "lifecycle_rules": 2,
              "website_enabled": 0, "replication": 1, "errors": {}}
    monkeypatch.setattr(security.aws_buckets, "get_acl", lambda *a, **k: ok({"Grants": []}))
    monkeypatch.setattr(security.aws_buckets, "get_ownership_controls",
                        lambda *a, **k: ok({"object_ownership": "BucketOwnerEnforced"}))
    monkeypatch.setattr(security.aws_policies, "get_bucket_policy", lambda *a, **k: ok({
        "Statement": [{"Sid": "D", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
                       "Resource": "*", "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}))
    findings = security.audit_bucket(fake_sm, bucket, None, "111122223333")
    assert not [f for f in findings if f["severity"] in ("CRITICAL", "HIGH")]


def test_security_denied_probes_yield_unknown(db, fake_sm, monkeypatch):
    bucket = {"name": "dark", "bpa": None, "public_access": "Unknown",
              "encryption_type": "Unknown", "versioning": "Unknown", "logging_enabled": 0,
              "object_lock": "Unknown", "lifecycle_rules": 0, "website_enabled": 0,
              "replication": 0, "errors": {"bpa": "permission", "encryption": "permission"}}
    monkeypatch.setattr(security.aws_buckets, "get_acl", lambda *a, **k: denied())
    monkeypatch.setattr(security.aws_buckets, "get_ownership_controls", lambda *a, **k: denied())
    monkeypatch.setattr(security.aws_policies, "get_bucket_policy", lambda *a, **k: denied())
    findings = security.audit_bucket(fake_sm, bucket, None, None)
    unknowns = [f for f in findings if f["confidence"] == "UNKNOWN"]
    assert unknowns, "denied probes should produce UNKNOWN-confidence findings"
    # nothing should claim CONFIRMED public access without evidence
    assert not [f for f in findings if f["rule_id"] == "SEC-PUB-1"]


def test_score_computation(tmp_env):
    findings = [{"severity": "CRITICAL"}, {"severity": "HIGH"}, {"severity": "INFO"}]
    score = security.compute_score(findings)
    assert score == 100 - 15 - 7


# -------------------------------------------------------------- migration ---

def test_migration_filters_and_mapping():
    spec = {"src_prefix": "in/", "dst_prefix": "out/", "regex": r"\.csv$",
            "min_size": 50}
    obj = {"key": "in/a.csv", "size": 100, "last_modified": "2025-01-01",
           "storage_class": "STANDARD"}
    assert migration._match_filters(obj, spec)
    assert migration._map_key("in/a.csv", spec) == "out/a.csv"
    assert not migration._match_filters({**obj, "key": "in/a.txt"}, spec)
    assert not migration._match_filters({**obj, "size": 10}, spec)


def test_migration_date_and_class_filters():
    spec = {"modified_after": "2025-06-01", "storage_classes": ["GLACIER"]}
    obj = {"key": "k", "size": 1, "last_modified": "2025-07-01",
           "storage_class": "GLACIER"}
    assert migration._match_filters(obj, spec)
    assert not migration._match_filters({**obj, "last_modified": "2025-01-01"}, spec)
    assert not migration._match_filters({**obj, "storage_class": "STANDARD"}, spec)


# ---------------------------------------------------------------- transfer --

def test_transfer_item_store(db):
    transfer_svc.add_items(db, "job-1", [
        {"src_bucket": "a", "src_key": "k1", "dst_bucket": "b", "dst_key": "k1", "size": 10},
        {"src_bucket": "a", "src_key": "k2", "dst_bucket": "b", "dst_key": "k2", "size": 20},
    ])
    stats = transfer_svc.item_stats(db, "job-1")
    assert stats["total"] == 2 and stats["total_bytes"] == 30
    pend = transfer_svc.pending_items(db, "job-1")
    assert len(pend) == 2
    db.execute("UPDATE transfer_items SET status='done' WHERE src_key='k1'")
    assert len(transfer_svc.pending_items(db, "job-1")) == 1


def test_token_bucket_limits_rate():
    tb = transfer_svc.TokenBucket(1000)  # 1000 B/s
    tb.consume(1000)  # drains capacity
    start = time.monotonic()
    tb.consume(500)
    assert time.monotonic() - start >= 0.3


def test_adaptive_limiter():
    lim = transfer_svc.AdaptiveLimiter(4)
    lim.on_throttle()
    assert lim.limit == 3
    for _ in range(20):
        lim.on_success()
    assert lim.limit == 4


# ---------------------------------------------------------------- exports ---

def test_export_formats():
    rows = [{"a": 1, "b": "x"}, {"a": 2, "b": "y,z"}]
    csv_out, mime = reporting.export_rows(rows, "csv")
    assert "a,b" in csv_out and '"y,z"' in csv_out and mime == "text/csv"
    json_out, _ = reporting.export_rows(rows, "json")
    assert '"a": 1' in json_out
    md_out, _ = reporting.export_rows(rows, "md", "T")
    assert md_out.startswith("# T") and "| a | b |" in md_out
    html_out, _ = reporting.export_rows(rows, "html", "T")
    assert "<table>" in html_out and "<td>1</td>" in html_out


def test_report_persistence(db, tmp_env):
    out = reporting.save_report(db, "test", "Test Report", "md", "# hi", None, {"n": 1})
    rpt = reporting.get_report(db, out["report_id"])
    assert rpt["title"] == "Test Report"
    assert open(rpt["path"]).read() == "# hi"
    reporting.delete_report(db, out["report_id"])
    assert reporting.get_report(db, out["report_id"]) is None

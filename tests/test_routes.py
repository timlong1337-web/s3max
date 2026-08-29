"""Flask page routes + JSON API endpoints (no real AWS)."""

import json


PAGES = ["/dashboard", "/buckets", "/bucket/some-bucket", "/bucket/some-bucket/objects",
         "/objects", "/object?bucket=b&key=k", "/versions", "/inventory", "/security",
         "/policies", "/encryption", "/lifecycle", "/replication", "/recovery",
         "/migrations", "/transfers", "/batch", "/jobs", "/checksums", "/performance",
         "/cost", "/reports", "/settings"]


def test_index_redirects(client):
    assert client.get("/").status_code == 302


def test_all_pages_render(client):
    for page in PAGES:
        resp = client.get(page)
        assert resp.status_code == 200, page
        assert b"S3X" in resp.data, page


def test_api_profiles(client):
    data = client.get("/api/profiles").get_json()
    assert "profiles" in data and "region" in data


def test_api_dashboard_shape(client):
    data = client.get("/api/dashboard").get_json()
    assert "summary" in data and "jobs" in data and "cost" in data
    assert data["summary"]["bucket_count"] == 0


def test_api_buckets_empty(client):
    data = client.get("/api/buckets").get_json()
    assert data["total"] == 0 and data["items"] == []


def test_api_buckets_export(client):
    resp = client.get("/api/buckets?format=csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["Content-Type"]


def test_api_policy_analyze(client):
    resp = client.post("/api/policy/analyze", json={"policy": {
        "Statement": [{"Sid": "S", "Effect": "Allow", "Principal": "*",
                       "Action": "s3:GetObject", "Resource": "*"}]}})
    data = resp.get_json()
    assert data["stats"]["statements"] == 1
    assert any(f["rule_id"] == "POL-001" for f in data["findings"])


def test_api_policy_analyze_invalid_json(client):
    resp = client.post("/api/policy/analyze", json={"policy": "{not json"})
    assert resp.status_code == 400


def test_api_policy_explain(client):
    resp = client.post("/api/policy/explain", json={
        "policy": {"Statement": [{"Effect": "Allow", "Principal": "*",
                                  "Action": "s3:GetObject", "Resource": "arn:aws:s3:::b/*"}]},
        "principal": "arn:aws:iam::42:user/u", "action": "s3:GetObject",
        "resource": "arn:aws:s3:::b/k"})
    assert resp.get_json()["verdict"] == "ALLOWED"


def test_api_jobs_empty(client):
    data = client.get("/api/jobs").get_json()
    assert data["items"] == []


def test_api_job_missing_404(client):
    assert client.get("/api/job/nope").status_code == 404


def test_api_object_requires_params(client):
    assert client.get("/api/object").status_code == 400


def test_api_delete_requires_confirmation(client):
    resp = client.post("/api/object/delete", json={"bucket": "b", "key": "k"})
    data = resp.get_json()
    assert data["dry_run"] is True and data["requires_confirmation"] is True


def test_api_move_requires_confirmation(client):
    resp = client.post("/api/object/move", json={
        "src_bucket": "a", "src_key": "k", "dst_bucket": "b", "dst_key": "k"})
    assert resp.get_json()["dry_run"] is True


def test_api_migration_requires_confirmation(client):
    resp = client.post("/api/migration", json={"spec": {
        "src_bucket": "a", "dst_bucket": "b"}})
    assert resp.get_json()["dry_run"] is True


def test_api_transfer_validates_items(client):
    resp = client.post("/api/transfer", json={"items": [{"src_bucket": "a"}]})
    assert resp.status_code == 400
    resp2 = client.post("/api/transfer", json={"items": []})
    assert resp2.status_code == 400


def test_api_lifecycle_simulate_validation(client):
    resp = client.post("/api/lifecycle/simulate", json={})
    assert resp.status_code == 400


def test_api_reports_generate_validation(client):
    resp = client.post("/api/reports/generate", json={"kind": "bogus"})
    assert resp.status_code == 400
    # security report without a scan -> 409
    resp2 = client.post("/api/reports/generate", json={"kind": "security"})
    assert resp2.status_code == 409


def test_api_settings(client):
    data = client.get("/api/settings").get_json()
    assert "config" in data and "pricing" in data
    # never leak secrets
    assert "aws_secret" not in json.dumps(data).lower()


def test_api_search_short_query(client):
    data = client.get("/api/search?q=a").get_json()
    assert data["results"] == []


def test_api_audit_log_records_operations(client):
    client.post("/api/profile", json={"region": "eu-west-1"})
    data = client.get("/api/audit").get_json()
    assert any(i["operation"] == "profile.switch" for i in data["items"])


def test_api_batch_validation(client):
    resp = client.post("/api/batch/create", json={"kind": "copy"})
    assert resp.status_code == 400


def test_api_recovery_flow_validation(client):
    resp = client.post("/api/recovery/plan", json={"bucket": "b"})
    assert resp.status_code == 400
    resp2 = client.post("/api/recovery/execute", json={"plan_id": "missing"})
    assert resp2.status_code == 404

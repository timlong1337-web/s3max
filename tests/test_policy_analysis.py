"""Policy analyzer: findings, condition handling, access explanation."""

from s3x.services.policy_analysis import (analyze_policy, condition_summary,
                                          explain_access, normalize_policy,
                                          principal_account)

PUBLIC_READ = {
    "Version": "2012-10-17",
    "Statement": [{
        "Sid": "PublicRead", "Effect": "Allow", "Principal": "*",
        "Action": "s3:GetObject", "Resource": "arn:aws:s3:::web/*",
    }],
}

PUBLIC_WRITE = {
    "Statement": [{
        "Effect": "Allow", "Principal": {"AWS": "*"},
        "Action": ["s3:PutObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::web/*",
    }],
}

CONDITIONED = {
    "Statement": [{
        "Sid": "VpcOnly", "Effect": "Allow", "Principal": "*",
        "Action": "s3:GetObject", "Resource": "arn:aws:s3:::internal/*",
        "Condition": {"StringEquals": {"aws:SourceVpce": "vpce-12345"}},
    }],
}

CROSS_ACCOUNT = {
    "Statement": [{
        "Sid": "Partner", "Effect": "Allow",
        "Principal": {"AWS": "arn:aws:iam::999988887777:root"},
        "Action": "s3:GetObject", "Resource": "arn:aws:s3:::data/*",
    }],
}

TLS_DENY = {
    "Statement": [
        {"Sid": "AllowAll", "Effect": "Allow",
         "Principal": {"AWS": "arn:aws:iam::111122223333:root"},
         "Action": "s3:*", "Resource": "*"},
        {"Sid": "DenyInsecure", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
         "Resource": "*", "Condition": {"Bool": {"aws:SecureTransport": "false"}}},
    ],
}


def rule_ids(analysis):
    return {f["rule_id"] for f in analysis["findings"]}


def test_public_read_flagged_high():
    a = analyze_policy(PUBLIC_READ, owner_account="111122223333", resource_name="web")
    f = next(f for f in a["findings"] if f["rule_id"] == "POL-001")
    assert f["severity"] == "HIGH"
    assert f["confidence"] == "CONFIRMED"


def test_public_write_flagged_critical():
    a = analyze_policy(PUBLIC_WRITE)
    f = next(f for f in a["findings"] if f["rule_id"] == "POL-001")
    assert f["severity"] == "CRITICAL"


def test_conditioned_wildcard_downgraded():
    a = analyze_policy(CONDITIONED)
    assert "POL-001" not in rule_ids(a)
    assert "POL-002" in rule_ids(a)


def test_cross_account_detected():
    a = analyze_policy(CROSS_ACCOUNT, owner_account="111122223333")
    f = next(f for f in a["findings"] if f["rule_id"] == "POL-006")
    assert "999988887777" in f["evidence"]["accounts"]


def test_no_cross_account_for_same_account():
    a = analyze_policy(CROSS_ACCOUNT, owner_account="999988887777")
    assert "POL-006" not in rule_ids(a)


def test_tls_deny_suppresses_pol007():
    a = analyze_policy(TLS_DENY, owner_account="111122223333")
    assert "POL-007" not in rule_ids(a)
    a2 = analyze_policy(PUBLIC_READ)
    assert "POL-007" in rule_ids(a2)


def test_wildcard_action_flagged():
    a = analyze_policy(TLS_DENY, owner_account="111122223333")
    assert "POL-003" in rule_ids(a)


def test_principal_account_parsing():
    assert principal_account("arn:aws:iam::123456789012:role/x") == "123456789012"
    assert principal_account("123456789012") == "123456789012"
    assert principal_account("*") is None


def test_condition_summary_tls():
    cs = condition_summary({"Bool": {"aws:SecureTransport": "false"}})
    assert cs["denies_insecure_transport"]
    cs2 = condition_summary({"StringEquals": {"aws:SourceIp": "1.2.3.4"}})
    assert cs2["source_ip"] == ["1.2.3.4"]
    assert cs2["restrictive"]


def test_normalize_handles_single_statement_dict():
    stmts = normalize_policy({"Statement": {"Effect": "Allow", "Principal": "*",
                                            "Action": "s3:GetObject", "Resource": "*"}})
    assert len(stmts) == 1


def test_explain_allowed():
    out = explain_access(PUBLIC_READ, "arn:aws:iam::42:user/x", "s3:GetObject",
                         "arn:aws:s3:::web/index.html")
    assert out["verdict"] == "ALLOWED"


def test_explain_denied_by_explicit_deny():
    out = explain_access(TLS_DENY, "arn:aws:iam::111122223333:root", "s3:GetObject",
                         "arn:aws:s3:::any/key")
    assert out["verdict"] == "DENIED"


def test_explain_not_matching():
    out = explain_access(PUBLIC_READ, "arn:aws:iam::42:user/x", "s3:PutObject",
                         "arn:aws:s3:::web/index.html")
    assert out["verdict"] == "NOT_ALLOWED_HERE"


def test_explain_conditional():
    out = explain_access(CONDITIONED, "arn:aws:iam::42:user/x", "s3:GetObject",
                         "arn:aws:s3:::internal/data")
    assert out["verdict"] == "ALLOWED_IF_CONDITIONS"

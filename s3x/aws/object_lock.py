"""Object Lock configuration, retention, and legal hold."""

from __future__ import annotations

from typing import Any

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_object_lock_configuration(sm: SessionManager, bucket: str,
                                  profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_object_lock_configuration(Bucket=bucket),
                   "s3:GetObjectLockConfiguration", bucket)
    if res.ok and res.data:
        cfg = res.data.get("ObjectLockConfiguration", {})
        rule = (cfg.get("Rule") or {}).get("DefaultRetention", {})
        res.data = {
            "enabled": cfg.get("ObjectLockEnabled") == "Enabled",
            "default_mode": rule.get("Mode"),
            "default_days": rule.get("Days"),
            "default_years": rule.get("Years"),
        }
    return res


def get_object_retention(sm: SessionManager, bucket: str, key: str,
                         version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id
    res = aws_call(lambda: s3.get_object_retention(**kwargs),
                   "s3:GetObjectRetention", f"{bucket}/{key}")
    if res.ok and res.data:
        ret = res.data.get("Retention", {})
        res.data = {
            "mode": ret.get("Mode"),
            "retain_until": ret["RetainUntilDate"].isoformat() if ret.get("RetainUntilDate") else None,
        }
    return res


def get_object_legal_hold(sm: SessionManager, bucket: str, key: str,
                          version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id
    res = aws_call(lambda: s3.get_object_legal_hold(**kwargs),
                   "s3:GetObjectLegalHold", f"{bucket}/{key}")
    if res.ok and res.data:
        res.data = {"status": res.data.get("LegalHold", {}).get("Status", "OFF")}
    return res


def put_object_legal_hold(sm: SessionManager, bucket: str, key: str, status: str,
                          version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key,
                              "LegalHold": {"Status": status}}
    if version_id:
        kwargs["VersionId"] = version_id
    return aws_call(lambda: s3.put_object_legal_hold(**kwargs),
                    "s3:PutObjectLegalHold", f"{bucket}/{key}")

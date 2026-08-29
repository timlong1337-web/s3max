"""Lifecycle configuration wrappers."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_lifecycle(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_lifecycle_configuration(Bucket=bucket),
                   "s3:GetLifecycleConfiguration", bucket)
    if res.ok and res.data:
        res.data = res.data.get("Rules", [])
    elif res.unconfigured:
        res.data = []
    return res


def put_lifecycle(sm: SessionManager, bucket: str, rules: list[dict],
                  profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(
        lambda: s3.put_bucket_lifecycle_configuration(
            Bucket=bucket, LifecycleConfiguration={"Rules": rules}),
        "s3:PutLifecycleConfiguration", bucket)


def delete_lifecycle(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.delete_bucket_lifecycle(Bucket=bucket),
                    "s3:DeleteBucketLifecycle", bucket)

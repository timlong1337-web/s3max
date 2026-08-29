"""Bucket policy retrieval and mutation."""

from __future__ import annotations

import json

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_bucket_policy(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_policy(Bucket=bucket), "s3:GetBucketPolicy", bucket)
    if res.ok and res.data:
        try:
            res.data = json.loads(res.data.get("Policy", "{}"))
        except json.JSONDecodeError:
            res.data = {"_raw": res.data.get("Policy")}
    return res


def put_bucket_policy(sm: SessionManager, bucket: str, policy: dict,
                      profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy)),
                    "s3:PutBucketPolicy", bucket)


def delete_bucket_policy(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.delete_bucket_policy(Bucket=bucket), "s3:DeleteBucketPolicy", bucket)


def get_account_public_access_block(sm: SessionManager, account_id: str,
                                    profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(profile=profile)
    res = aws_call(lambda: ctl.get_public_access_block(AccountId=account_id),
                   "s3:GetAccountPublicAccessBlock", account_id)
    if res.ok and res.data:
        cfg = res.data.get("PublicAccessBlockConfiguration", {})
        res.data = {
            "block_public_acls": cfg.get("BlockPublicAcls", False),
            "ignore_public_acls": cfg.get("IgnorePublicAcls", False),
            "block_public_policy": cfg.get("BlockPublicPolicy", False),
            "restrict_public_buckets": cfg.get("RestrictPublicBuckets", False),
        }
    return res

"""Bucket encryption configuration wrappers."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_bucket_encryption(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_encryption(Bucket=bucket), "s3:GetBucketEncryption", bucket)
    if res.ok and res.data:
        rules = res.data.get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
        if rules:
            rule = rules[0]
            default = rule.get("ApplyServerSideEncryptionByDefault", {})
            res.data = {
                "sse_algorithm": default.get("SSEAlgorithm"),
                "kms_key": default.get("KMSMasterKeyID"),
                "bucket_key_enabled": rule.get("BucketKeyEnabled", False),
            }
        else:
            res.data = None
            res.unconfigured = True
    return res


def put_bucket_encryption(sm: SessionManager, bucket: str, algorithm: str = "AES256",
                          kms_key: str | None = None, bucket_key: bool | None = None,
                          profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    default: dict = {"SSEAlgorithm": algorithm}
    if kms_key and algorithm in ("aws:kms", "aws:kms:dsse"):
        default["KMSMasterKeyID"] = kms_key
    rule: dict = {"ApplyServerSideEncryptionByDefault": default}
    if bucket_key is not None:
        rule["BucketKeyEnabled"] = bucket_key
    return aws_call(
        lambda: s3.put_bucket_encryption(
            Bucket=bucket,
            ServerSideEncryptionConfiguration={"Rules": [rule]}),
        "s3:PutBucketEncryption", bucket)


def describe_kms_key(sm: SessionManager, key_id: str, region: str | None = None,
                     profile: str | None = None) -> AwsResult:
    kms = sm.client("kms", region=region, profile=profile)
    res = aws_call(lambda: kms.describe_key(KeyId=key_id), "kms:DescribeKey", key_id)
    if res.ok and res.data:
        meta = res.data.get("KeyMetadata", {})
        res.data = {
            "key_id": meta.get("KeyId"), "arn": meta.get("Arn"),
            "state": meta.get("KeyState"), "manager": meta.get("KeyManager"),
            "description": meta.get("Description"),
            "rotation_enabled": None,
        }
    return res


def get_kms_key_policy(sm: SessionManager, key_id: str, region: str | None = None,
                       profile: str | None = None) -> AwsResult:
    import json
    kms = sm.client("kms", region=region, profile=profile)
    res = aws_call(lambda: kms.get_key_policy(KeyId=key_id, PolicyName="default"),
                   "kms:GetKeyPolicy", key_id)
    if res.ok and res.data:
        try:
            res.data = json.loads(res.data.get("Policy", "{}"))
        except json.JSONDecodeError:
            res.data = {"_raw": res.data.get("Policy")}
    return res

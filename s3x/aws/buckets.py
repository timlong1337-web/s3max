"""Bucket-level S3 API wrappers.

Every function returns an ``AwsResult``; inspection calls treat
"not configured" responses as ok/unconfigured so the UI can render
"Not configured" instead of an error.
"""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def list_buckets(sm: SessionManager, profile: str | None = None) -> AwsResult:
    """All general-purpose buckets (paginated ListBuckets)."""
    s3 = sm.s3(profile=profile)
    buckets: list[dict] = []

    def _list():
        paginator = s3.get_paginator("list_buckets")
        for page in paginator.paginate():
            for b in page.get("Buckets", []):
                buckets.append({
                    "name": b["Name"],
                    "created": b["CreationDate"].isoformat() if b.get("CreationDate") else None,
                    "region": b.get("BucketRegion"),
                    "type": "general",
                })
        return buckets

    return aws_call(_list, "s3:ListBuckets")


def list_directory_buckets(sm: SessionManager, region: str | None = None,
                           profile: str | None = None) -> AwsResult:
    """S3 Express One Zone directory buckets (regional API)."""
    s3 = sm.s3(region=region, profile=profile)

    def _list():
        out = []
        paginator = s3.get_paginator("list_directory_buckets")
        for page in paginator.paginate():
            for b in page.get("Buckets", []):
                out.append({
                    "name": b["Name"],
                    "created": b["CreationDate"].isoformat() if b.get("CreationDate") else None,
                    "region": b.get("BucketRegion") or region,
                    "type": "directory",
                })
        return out

    return aws_call(_list, "s3:ListDirectoryBuckets")


def head_bucket(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.head_bucket(Bucket=bucket), "s3:HeadBucket", bucket)


def get_versioning(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_versioning(Bucket=bucket), "s3:GetBucketVersioning", bucket)
    if res.ok and res.data is not None:
        res.data = {"status": res.data.get("Status", "Disabled"),
                    "mfa_delete": res.data.get("MFADelete", "Disabled")}
    return res


def get_tagging(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_tagging(Bucket=bucket), "s3:GetBucketTagging", bucket)
    if res.ok and res.data:
        res.data = {t["Key"]: t["Value"] for t in res.data.get("TagSet", [])}
    elif res.unconfigured:
        res.data = {}
    return res


def get_acl(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.get_bucket_acl(Bucket=bucket), "s3:GetBucketAcl", bucket)


def get_public_access_block(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_public_access_block(Bucket=bucket),
                   "s3:GetPublicAccessBlock", bucket)
    if res.ok and res.data:
        cfg = res.data.get("PublicAccessBlockConfiguration", {})
        res.data = {
            "block_public_acls": cfg.get("BlockPublicAcls", False),
            "ignore_public_acls": cfg.get("IgnorePublicAcls", False),
            "block_public_policy": cfg.get("BlockPublicPolicy", False),
            "restrict_public_buckets": cfg.get("RestrictPublicBuckets", False),
        }
    return res


def get_policy_status(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_policy_status(Bucket=bucket),
                   "s3:GetBucketPolicyStatus", bucket)
    if res.ok and res.data:
        res.data = {"is_public": res.data.get("PolicyStatus", {}).get("IsPublic", False)}
    return res


def get_ownership_controls(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_ownership_controls(Bucket=bucket),
                   "s3:GetBucketOwnershipControls", bucket)
    if res.ok and res.data:
        rules = res.data.get("OwnershipControls", {}).get("Rules", [])
        res.data = {"object_ownership": rules[0].get("ObjectOwnership") if rules else None}
    return res


def get_logging(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_logging(Bucket=bucket), "s3:GetBucketLogging", bucket)
    if res.ok and res.data is not None:
        enabled = res.data.get("LoggingEnabled")
        res.data = ({"enabled": True, "target_bucket": enabled.get("TargetBucket"),
                     "target_prefix": enabled.get("TargetPrefix")} if enabled
                    else {"enabled": False})
    return res


def get_website(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.get_bucket_website(Bucket=bucket), "s3:GetBucketWebsite", bucket)


def get_cors(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_cors(Bucket=bucket), "s3:GetBucketCors", bucket)
    if res.ok and res.data:
        res.data = res.data.get("CORSRules", [])
    return res


def get_accelerate(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_accelerate_configuration(Bucket=bucket),
                   "s3:GetAccelerateConfiguration", bucket)
    if res.ok and res.data is not None:
        res.data = {"status": res.data.get("Status", "Suspended")}
    return res


def get_request_payment(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_request_payment(Bucket=bucket),
                   "s3:GetBucketRequestPayment", bucket)
    if res.ok and res.data is not None:
        res.data = {"payer": res.data.get("Payer", "BucketOwner")}
    return res


def put_tagging(sm: SessionManager, bucket: str, tags: dict[str, str],
                profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    tag_set = [{"Key": k, "Value": v} for k, v in tags.items()]
    return aws_call(lambda: s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": tag_set}),
                    "s3:PutBucketTagging", bucket)

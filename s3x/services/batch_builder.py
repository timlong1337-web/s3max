"""S3 Batch Operations job builder.

Builds boto3-native Operation / Manifest / Report structures from simple UI
selections, writes CSV manifests to S3, and previews affected objects before
the job is created (the AWS-side confirmation flow is preserved via
ConfirmationRequired=True).
"""

from __future__ import annotations

import io
import logging

from ..aws import batch as aws_batch
from ..aws.session import SessionManager
from ..errors import AwsResult, aws_call

log = logging.getLogger("s3x.batch")

SUPPORTED_OPERATIONS = {
    "copy": "S3PutObjectCopy",
    "tag": "S3PutObjectTagging",
    "delete_tagging": "S3DeleteObjectTagging",
    "acl": "S3PutObjectAcl",
    "restore": "S3InitiateRestoreObject",
    "legal_hold": "S3PutObjectLegalHold",
    "retention": "S3PutObjectRetention",
}


def build_operation(kind: str, options: dict) -> dict:
    """Translate a UI operation spec into the CreateJob Operation structure."""
    if kind == "copy":
        target = options.get("target_bucket")
        op: dict = {"S3PutObjectCopy": {
            "TargetResource": f"arn:aws:s3:::{target}",
        }}
        if options.get("target_prefix"):
            op["S3PutObjectCopy"]["TargetKeyPrefix"] = options["target_prefix"]
        if options.get("storage_class"):
            op["S3PutObjectCopy"]["StorageClass"] = options["storage_class"]
        if options.get("sse"):
            op["S3PutObjectCopy"]["NewObjectMetadata"] = {"SSEAlgorithm": options["sse"]}
        return op
    if kind == "tag":
        tags = options.get("tags", {})
        return {"S3PutObjectTagging": {
            "TagSet": [{"Key": k, "Value": v} for k, v in tags.items()]}}
    if kind == "delete_tagging":
        return {"S3DeleteObjectTagging": {}}
    if kind == "restore":
        return {"S3InitiateRestoreObject": {
            "ExpirationInDays": int(options.get("days", 7)),
            "GlacierJobTier": "BULK" if options.get("tier", "").lower() == "bulk" else "STANDARD"}}
    if kind == "legal_hold":
        return {"S3PutObjectLegalHold": {
            "LegalHold": {"Status": options.get("status", "OFF")}}}
    if kind == "retention":
        retention: dict = {"Mode": options.get("mode", "GOVERNANCE")}
        if options.get("retain_until"):
            retention["RetainUntilDate"] = options["retain_until"]
        return {"S3PutObjectRetention": {"Retention": retention}}
    raise ValueError(f"Unsupported batch operation '{kind}'")


def write_manifest(sm: SessionManager, manifest_bucket: str, manifest_key: str,
                   items: list[dict], profile: str | None = None) -> AwsResult:
    """Write a CSV manifest (bucket,key[,version]) to S3; returns its ETag."""
    buf = io.StringIO()
    has_versions = any(it.get("version_id") for it in items)
    for it in items:
        if has_versions:
            buf.write(f"{it['bucket']},{it['key']},{it.get('version_id') or ''}\n")
        else:
            buf.write(f"{it['bucket']},{it['key']}\n")
    body = buf.getvalue().encode()
    s3 = sm.s3_for_bucket(manifest_bucket, profile)
    res = aws_call(lambda: s3.put_object(Bucket=manifest_bucket, Key=manifest_key, Body=body),
                   "s3:PutObject(manifest)", f"{manifest_bucket}/{manifest_key}")
    if res.ok:
        res.data = {
            "etag": (res.data.get("ETag") or "").strip('"'),
            "arn": f"arn:aws:s3:::{manifest_bucket}/{manifest_key}",
            "fields": (["Bucket", "Key", "VersionId"] if has_versions else ["Bucket", "Key"]),
        }
    return res


def create_batch_job(sm: SessionManager, account_id: str, *, kind: str, options: dict,
                     manifest_arn: str, manifest_etag: str, manifest_fields: list[str],
                     report_bucket: str, role_arn: str, description: str,
                     region: str | None = None, priority: int = 10,
                     profile: str | None = None) -> AwsResult:
    operation = build_operation(kind, options)
    manifest = {
        "Spec": {"Format": "S3BatchOperations_CSV_20180820", "Fields": manifest_fields},
        "Location": {"ObjectArn": manifest_arn, "ETag": manifest_etag},
    }
    report = {
        "Bucket": f"arn:aws:s3:::{report_bucket}",
        "Format": "Report_CSV_20180820",
        "Enabled": True,
        "Prefix": "s3x-batch-reports",
        "ReportScope": "AllTasks",
    }
    return aws_batch.create_job(
        sm, account_id, operation=operation, manifest=manifest, report=report,
        role_arn=role_arn, priority=priority, description=description,
        confirmation_required=True, region=region, profile=profile)

"""Replication configuration wrappers."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_replication(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_replication(Bucket=bucket),
                   "s3:GetReplicationConfiguration", bucket)
    if res.ok and res.data:
        cfg = res.data.get("ReplicationConfiguration", {})
        rules = []
        for r in cfg.get("Rules", []):
            dest = r.get("Destination", {})
            rules.append({
                "id": r.get("ID"),
                "status": r.get("Status"),
                "priority": r.get("Priority"),
                "prefix": (r.get("Filter", {}) or {}).get("Prefix",
                          r.get("Prefix", "")),
                "destination_bucket": (dest.get("Bucket") or "").replace("arn:aws:s3:::", ""),
                "destination_storage_class": dest.get("StorageClass"),
                "destination_account": dest.get("Account"),
                "replica_kms_key": (dest.get("EncryptionConfiguration") or {}).get("ReplicaKmsKeyID"),
                "delete_marker_replication": (r.get("DeleteMarkerReplication") or {}).get("Status"),
                "replication_time": ((dest.get("ReplicationTime") or {}).get("Status")),
                "metrics": ((dest.get("Metrics") or {}).get("Status")),
                "existing_object_replication": (r.get("ExistingObjectReplication") or {}).get("Status"),
            })
        res.data = {"role": cfg.get("Role"), "rules": rules}
    return res


def delete_replication(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.delete_bucket_replication(Bucket=bucket),
                    "s3:DeleteBucketReplication", bucket)

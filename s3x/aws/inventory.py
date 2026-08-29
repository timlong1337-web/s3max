"""S3 Inventory configuration (the AWS-managed inventory reports)."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def list_inventory_configurations(sm: SessionManager, bucket: str,
                                  profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)

    def _list():
        out = []
        token = None
        while True:
            kwargs = {"Bucket": bucket}
            if token:
                kwargs["ContinuationToken"] = token
            resp = s3.list_bucket_inventory_configurations(**kwargs)
            for cfg in resp.get("InventoryConfigurationList", []):
                dest = (cfg.get("Destination", {}) or {}).get("S3BucketDestination", {})
                out.append({
                    "id": cfg.get("Id"),
                    "enabled": cfg.get("IsEnabled", False),
                    "included_versions": cfg.get("IncludedObjectVersions"),
                    "frequency": (cfg.get("Schedule") or {}).get("Frequency"),
                    "destination_bucket": (dest.get("Bucket") or "").replace("arn:aws:s3:::", ""),
                    "destination_prefix": dest.get("Prefix"),
                    "format": dest.get("Format"),
                    "fields": cfg.get("OptionalFields", []),
                    "prefix_filter": (cfg.get("Filter") or {}).get("Prefix"),
                })
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return out

    return aws_call(_list, "s3:ListBucketInventoryConfigurations", bucket)

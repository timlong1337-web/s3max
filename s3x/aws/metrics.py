"""CloudWatch storage metrics for S3 (free daily storage metrics)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..errors import AwsResult, aws_call
from .session import SessionManager

STORAGE_TYPES = [
    "StandardStorage", "StandardIAStorage", "StandardIASizeOverhead",
    "OneZoneIAStorage", "ReducedRedundancyStorage", "GlacierStorage",
    "GlacierInstantRetrievalStorage", "DeepArchiveStorage",
    "IntelligentTieringFAStorage", "IntelligentTieringIAStorage",
    "IntelligentTieringAAStorage", "IntelligentTieringAIAStorage",
    "IntelligentTieringDAAStorage", "GlacierObjectOverhead",
    "DeepArchiveObjectOverhead", "ExpressOneZone",
]

TYPE_TO_CLASS = {
    "StandardStorage": "STANDARD",
    "StandardIAStorage": "STANDARD_IA",
    "StandardIASizeOverhead": "STANDARD_IA",
    "OneZoneIAStorage": "ONEZONE_IA",
    "ReducedRedundancyStorage": "REDUCED_REDUNDANCY",
    "GlacierStorage": "GLACIER",
    "GlacierInstantRetrievalStorage": "GLACIER_IR",
    "DeepArchiveStorage": "DEEP_ARCHIVE",
    "IntelligentTieringFAStorage": "INTELLIGENT_TIERING",
    "IntelligentTieringIAStorage": "INTELLIGENT_TIERING",
    "IntelligentTieringAAStorage": "INTELLIGENT_TIERING",
    "IntelligentTieringAIAStorage": "INTELLIGENT_TIERING",
    "IntelligentTieringDAAStorage": "INTELLIGENT_TIERING",
    "GlacierObjectOverhead": "GLACIER",
    "DeepArchiveObjectOverhead": "DEEP_ARCHIVE",
    "ExpressOneZone": "EXPRESS_ONEZONE",
}


def bucket_storage_metrics(sm: SessionManager, bucket: str, region: str,
                           profile: str | None = None) -> AwsResult:
    """Latest BucketSizeBytes per storage type + NumberOfObjects for a bucket.

    CloudWatch publishes these daily for free; a bucket with no data simply
    returns zeros (new or empty bucket, or metrics not yet emitted).
    """
    cw = sm.client("cloudwatch", region=region, profile=profile)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=3)

    def _fetch():
        queries = []
        for i, st in enumerate(STORAGE_TYPES):
            queries.append({
                "Id": f"size{i}",
                "MetricStat": {
                    "Metric": {
                        "Namespace": "AWS/S3", "MetricName": "BucketSizeBytes",
                        "Dimensions": [
                            {"Name": "BucketName", "Value": bucket},
                            {"Name": "StorageType", "Value": st},
                        ],
                    },
                    "Period": 86400, "Stat": "Average",
                },
                "ReturnData": True,
            })
        queries.append({
            "Id": "objcount",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/S3", "MetricName": "NumberOfObjects",
                    "Dimensions": [
                        {"Name": "BucketName", "Value": bucket},
                        {"Name": "StorageType", "Value": "AllStorageTypes"},
                    ],
                },
                "Period": 86400, "Stat": "Average",
            },
            "ReturnData": True,
        })
        resp = cw.get_metric_data(MetricDataQueries=queries, StartTime=start, EndTime=now)
        by_class: dict[str, float] = {}
        total = 0.0
        object_count = 0
        for r in resp.get("MetricDataResults", []):
            values = r.get("Values") or []
            if not values:
                continue
            latest = values[0]
            if r["Id"] == "objcount":
                object_count = int(latest)
            else:
                idx = int(r["Id"].replace("size", ""))
                cls = TYPE_TO_CLASS.get(STORAGE_TYPES[idx], "OTHER")
                by_class[cls] = by_class.get(cls, 0.0) + latest
                total += latest
        return {"bucket": bucket, "total_bytes": int(total),
                "object_count": object_count,
                "by_class": {k: int(v) for k, v in by_class.items()}}

    return aws_call(_fetch, "cloudwatch:GetMetricData", bucket)

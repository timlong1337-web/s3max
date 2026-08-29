"""Bucket event notification configuration."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def get_notifications(sm: SessionManager, bucket: str, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    res = aws_call(lambda: s3.get_bucket_notification_configuration(Bucket=bucket),
                   "s3:GetBucketNotification", bucket)
    if res.ok and res.data is not None:
        targets = []
        for cfg in res.data.get("LambdaFunctionConfigurations", []):
            targets.append(_fmt(cfg, "lambda", cfg.get("LambdaFunctionArn")))
        for cfg in res.data.get("QueueConfigurations", []):
            targets.append(_fmt(cfg, "sqs", cfg.get("QueueArn")))
        for cfg in res.data.get("TopicConfigurations", []):
            targets.append(_fmt(cfg, "sns", cfg.get("TopicArn")))
        if res.data.get("EventBridgeConfiguration") is not None:
            targets.append({"id": "eventbridge", "type": "eventbridge",
                            "target_arn": "aws.events (default bus)", "events": ["All events"],
                            "filters": []})
        res.data = targets
        if not targets:
            res.unconfigured = True
    return res


def _fmt(cfg: dict, kind: str, arn: str | None) -> dict:
    rules = ((cfg.get("Filter") or {}).get("Key") or {}).get("FilterRules", [])
    return {
        "id": cfg.get("Id"),
        "type": kind,
        "target_arn": arn,
        "events": cfg.get("Events", []),
        "filters": [{"name": r.get("Name"), "value": r.get("Value")} for r in rules],
    }

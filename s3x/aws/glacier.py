"""Glacier / archive restore operations."""

from __future__ import annotations

from typing import Any

from ..errors import AwsResult, aws_call
from .session import SessionManager

ARCHIVE_CLASSES = {"GLACIER", "DEEP_ARCHIVE", "GLACIER_IR"}
RESTORE_TIERS = {"Expedited", "Standard", "Bulk"}


def restore_object(sm: SessionManager, bucket: str, key: str, days: int = 7,
                   tier: str = "Standard", version_id: str | None = None,
                   profile: str | None = None) -> AwsResult:
    """Initiate a restore of an archived object."""
    if tier not in RESTORE_TIERS:
        tier = "Standard"
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {
        "Bucket": bucket, "Key": key,
        "RestoreRequest": {"Days": days, "GlacierJobParameters": {"Tier": tier}},
    }
    if version_id:
        kwargs["VersionId"] = version_id
    return aws_call(lambda: s3.restore_object(**kwargs), "s3:RestoreObject", f"{bucket}/{key}")


def parse_restore_header(restore: str | None) -> dict:
    """Parse the x-amz-restore header from HeadObject.

    e.g. 'ongoing-request="false", expiry-date="Fri, 21 Dec 2025 00:00:00 GMT"'
    """
    out = {"ongoing": None, "expiry": None, "restored": False}
    if not restore:
        return out
    ongoing = 'ongoing-request="true"' in restore
    out["ongoing"] = ongoing
    if 'expiry-date="' in restore:
        out["expiry"] = restore.split('expiry-date="', 1)[1].split('"', 1)[0]
    out["restored"] = (not ongoing) and out["expiry"] is not None
    return out

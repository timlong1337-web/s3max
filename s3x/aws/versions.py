"""Object version listing and restore-from-version operations."""

from __future__ import annotations

from typing import Any

from ..errors import AwsResult, aws_call
from .session import SessionManager


def list_versions_page(sm: SessionManager, bucket: str, prefix: str = "",
                       key_marker: str | None = None, version_marker: str | None = None,
                       max_keys: int = 200, delimiter: str | None = None,
                       profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)

    def _page():
        kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": min(max_keys, 1000)}
        if key_marker:
            kwargs["KeyMarker"] = key_marker
        if version_marker:
            kwargs["VersionIdMarker"] = version_marker
        if delimiter:
            kwargs["Delimiter"] = delimiter
        resp = s3.list_object_versions(**kwargs)
        versions = [{
            "key": v["Key"], "version_id": v.get("VersionId", "null"),
            "is_latest": v.get("IsLatest", False), "size": v.get("Size", 0),
            "etag": (v.get("ETag") or "").strip('"'),
            "storage_class": v.get("StorageClass", "STANDARD"),
            "last_modified": v["LastModified"].isoformat() if v.get("LastModified") else None,
            "delete_marker": False,
            "checksum_algorithm": (v.get("ChecksumAlgorithm") or [None])[0],
        } for v in resp.get("Versions", [])]
        markers = [{
            "key": m["Key"], "version_id": m.get("VersionId", "null"),
            "is_latest": m.get("IsLatest", False), "size": 0, "etag": None,
            "storage_class": None,
            "last_modified": m["LastModified"].isoformat() if m.get("LastModified") else None,
            "delete_marker": True, "checksum_algorithm": None,
        } for m in resp.get("DeleteMarkers", [])]
        combined = sorted(versions + markers,
                          key=lambda x: (x["key"], x["last_modified"] or ""), reverse=False)
        return {
            "versions": combined,
            "truncated": resp.get("IsTruncated", False),
            "next_key_marker": resp.get("NextKeyMarker"),
            "next_version_marker": resp.get("NextVersionIdMarker"),
            "prefixes": [p["Prefix"] for p in resp.get("CommonPrefixes", [])],
        }

    return aws_call(_page, "s3:ListObjectVersions", bucket)


def iter_versions(sm: SessionManager, bucket: str, prefix: str = "",
                  page_size: int = 1000, profile: str | None = None):
    """Streaming generator over all versions + delete markers under a prefix."""
    s3 = sm.s3_for_bucket(bucket, profile)
    paginator = s3.get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix,
                                   PaginationConfig={"PageSize": min(page_size, 1000)}):
        for v in page.get("Versions", []):
            yield {
                "key": v["Key"], "version_id": v.get("VersionId", "null"),
                "is_latest": v.get("IsLatest", False), "size": v.get("Size", 0),
                "etag": (v.get("ETag") or "").strip('"'),
                "storage_class": v.get("StorageClass", "STANDARD"),
                "last_modified": v["LastModified"].isoformat() if v.get("LastModified") else None,
                "delete_marker": False,
            }
        for m in page.get("DeleteMarkers", []):
            yield {
                "key": m["Key"], "version_id": m.get("VersionId", "null"),
                "is_latest": m.get("IsLatest", False), "size": 0, "etag": None,
                "storage_class": None,
                "last_modified": m["LastModified"].isoformat() if m.get("LastModified") else None,
                "delete_marker": True,
            }


def restore_version_as_current(sm: SessionManager, bucket: str, key: str,
                               version_id: str, profile: str | None = None) -> AwsResult:
    """Promote an old version to current by copying it over the key."""
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(
        lambda: s3.copy_object(
            Bucket=bucket, Key=key,
            CopySource={"Bucket": bucket, "Key": key, "VersionId": version_id}),
        "s3:CopyObject(restore-version)", f"{bucket}/{key}@{version_id}")


def remove_delete_marker(sm: SessionManager, bucket: str, key: str,
                         marker_version_id: str, profile: str | None = None) -> AwsResult:
    """Undelete: removing the delete marker resurfaces the previous version."""
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(
        lambda: s3.delete_object(Bucket=bucket, Key=key, VersionId=marker_version_id),
        "s3:DeleteObject(delete-marker)", f"{bucket}/{key}@{marker_version_id}")

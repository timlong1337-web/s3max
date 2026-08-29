"""Object-level S3 API wrappers with server-side pagination."""

from __future__ import annotations

from typing import Any

from ..errors import AwsResult, aws_call
from .session import SessionManager


def _fmt_obj(o: dict) -> dict:
    return {
        "key": o["Key"],
        "size": o.get("Size", 0),
        "last_modified": o["LastModified"].isoformat() if o.get("LastModified") else None,
        "etag": (o.get("ETag") or "").strip('"'),
        "storage_class": o.get("StorageClass", "STANDARD"),
        "checksum_algorithm": (o.get("ChecksumAlgorithm") or [None])[0],
        "owner": (o.get("Owner") or {}).get("DisplayName"),
        "restore_status": o.get("RestoreStatus"),
    }


def list_objects_page(sm: SessionManager, bucket: str, prefix: str = "",
                      delimiter: str = "/", token: str | None = None,
                      max_keys: int = 100, start_after: str | None = None,
                      profile: str | None = None) -> AwsResult:
    """One page of ListObjectsV2 — folder-style browsing with common prefixes."""
    s3 = sm.s3_for_bucket(bucket, profile)

    def _page():
        kwargs: dict[str, Any] = {
            "Bucket": bucket, "Prefix": prefix, "MaxKeys": min(max_keys, 1000),
            "FetchOwner": False,
            "OptionalObjectAttributes": ["RestoreStatus"],
        }
        if delimiter:
            kwargs["Delimiter"] = delimiter
        if token:
            kwargs["ContinuationToken"] = token
        if start_after:
            kwargs["StartAfter"] = start_after
        resp = s3.list_objects_v2(**kwargs)
        return {
            "objects": [_fmt_obj(o) for o in resp.get("Contents", [])],
            "prefixes": [p["Prefix"] for p in resp.get("CommonPrefixes", [])],
            "truncated": resp.get("IsTruncated", False),
            "next_token": resp.get("NextContinuationToken"),
            "key_count": resp.get("KeyCount", 0),
        }

    return aws_call(_page, "s3:ListObjectsV2", bucket)


def iter_objects(sm: SessionManager, bucket: str, prefix: str = "",
                 page_size: int = 1000, profile: str | None = None,
                 max_objects: int | None = None):
    """Streaming generator over all objects under a prefix (no delimiter).

    Raises botocore exceptions to the caller — callers wrap with aws_call
    semantics at the job level.
    """
    s3 = sm.s3_for_bucket(bucket, profile)
    paginator = s3.get_paginator("list_objects_v2")
    count = 0
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix,
                                   PaginationConfig={"PageSize": min(page_size, 1000)}):
        for o in page.get("Contents", []):
            yield _fmt_obj(o)
            count += 1
            if max_objects is not None and count >= max_objects:
                return


def head_object(sm: SessionManager, bucket: str, key: str,
                version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id

    def _head():
        resp = s3.head_object(**kwargs)
        return {
            "key": key,
            "bucket": bucket,
            "size": resp.get("ContentLength", 0),
            "last_modified": resp["LastModified"].isoformat() if resp.get("LastModified") else None,
            "etag": (resp.get("ETag") or "").strip('"'),
            "version_id": resp.get("VersionId"),
            "storage_class": resp.get("StorageClass", "STANDARD"),
            "content_type": resp.get("ContentType"),
            "cache_control": resp.get("CacheControl"),
            "content_disposition": resp.get("ContentDisposition"),
            "content_encoding": resp.get("ContentEncoding"),
            "encryption": resp.get("ServerSideEncryption", "None"),
            "kms_key": resp.get("SSEKMSKeyId"),
            "bucket_key_enabled": resp.get("BucketKeyEnabled"),
            "metadata": resp.get("Metadata", {}),
            "replication_status": resp.get("ReplicationStatus"),
            "object_lock_mode": resp.get("ObjectLockMode"),
            "object_lock_retain_until": (resp["ObjectLockRetainUntilDate"].isoformat()
                                         if resp.get("ObjectLockRetainUntilDate") else None),
            "object_lock_legal_hold": resp.get("ObjectLockLegalHoldStatus"),
            "restore": resp.get("Restore"),
            "expiration": resp.get("Expiration"),
            "parts_count": resp.get("PartsCount"),
            "checksum_crc32": resp.get("ChecksumCRC32"),
            "checksum_crc32c": resp.get("ChecksumCRC32C"),
            "checksum_crc64nvme": resp.get("ChecksumCRC64NVME"),
            "checksum_sha1": resp.get("ChecksumSHA1"),
            "checksum_sha256": resp.get("ChecksumSHA256"),
            "checksum_type": resp.get("ChecksumType"),
            "delete_marker": resp.get("DeleteMarker", False),
        }

    return aws_call(_head, "s3:HeadObject", f"{bucket}/{key}")


def get_object_attributes(sm: SessionManager, bucket: str, key: str,
                          version_id: str | None = None,
                          profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {
        "Bucket": bucket, "Key": key,
        "ObjectAttributes": ["ETag", "Checksum", "ObjectParts", "StorageClass", "ObjectSize"],
    }
    if version_id:
        kwargs["VersionId"] = version_id
    return aws_call(lambda: s3.get_object_attributes(**kwargs),
                    "s3:GetObjectAttributes", f"{bucket}/{key}")


def get_object_tagging(sm: SessionManager, bucket: str, key: str,
                       version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id
    res = aws_call(lambda: s3.get_object_tagging(**kwargs), "s3:GetObjectTagging", f"{bucket}/{key}")
    if res.ok and res.data:
        res.data = {t["Key"]: t["Value"] for t in res.data.get("TagSet", [])}
    return res


def put_object_tagging(sm: SessionManager, bucket: str, key: str, tags: dict[str, str],
                       version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {
        "Bucket": bucket, "Key": key,
        "Tagging": {"TagSet": [{"Key": k, "Value": v} for k, v in tags.items()]},
    }
    if version_id:
        kwargs["VersionId"] = version_id
    return aws_call(lambda: s3.put_object_tagging(**kwargs), "s3:PutObjectTagging", f"{bucket}/{key}")


def delete_object(sm: SessionManager, bucket: str, key: str,
                  version_id: str | None = None, profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id
    return aws_call(lambda: s3.delete_object(**kwargs), "s3:DeleteObject", f"{bucket}/{key}")


def delete_objects_batch(sm: SessionManager, bucket: str,
                         items: list[dict], profile: str | None = None) -> AwsResult:
    """items: [{'key': ..., 'version_id': optional}] — max 1000 per call."""
    s3 = sm.s3_for_bucket(bucket, profile)
    objs = []
    for it in items[:1000]:
        entry: dict[str, Any] = {"Key": it["key"]}
        if it.get("version_id"):
            entry["VersionId"] = it["version_id"]
        objs.append(entry)
    res = aws_call(lambda: s3.delete_objects(Bucket=bucket, Delete={"Objects": objs, "Quiet": False}),
                   "s3:DeleteObjects", bucket)
    if res.ok and res.data:
        res.data = {
            "deleted": [{"key": d.get("Key"), "version_id": d.get("VersionId"),
                         "delete_marker": d.get("DeleteMarker", False)}
                        for d in res.data.get("Deleted", [])],
            "errors": [{"key": e.get("Key"), "code": e.get("Code"), "message": e.get("Message")}
                       for e in res.data.get("Errors", [])],
        }
    return res


def copy_object(sm: SessionManager, src_bucket: str, src_key: str,
                dst_bucket: str, dst_key: str, src_version: str | None = None,
                storage_class: str | None = None, metadata: dict | None = None,
                metadata_directive: str = "COPY", tagging_directive: str = "COPY",
                sse: str | None = None, kms_key: str | None = None,
                profile: str | None = None) -> AwsResult:
    """Single-request copy (<= 5 GB). Larger copies go through the transfer engine."""
    s3 = sm.s3_for_bucket(dst_bucket, profile)
    source: dict[str, Any] = {"Bucket": src_bucket, "Key": src_key}
    if src_version:
        source["VersionId"] = src_version
    kwargs: dict[str, Any] = {
        "Bucket": dst_bucket, "Key": dst_key, "CopySource": source,
        "MetadataDirective": metadata_directive, "TaggingDirective": tagging_directive,
    }
    if storage_class:
        kwargs["StorageClass"] = storage_class
    if metadata is not None:
        kwargs["Metadata"] = metadata
        kwargs["MetadataDirective"] = "REPLACE"
    if sse:
        kwargs["ServerSideEncryption"] = sse
    if kms_key:
        kwargs["SSEKMSKeyId"] = kms_key
    return aws_call(lambda: s3.copy_object(**kwargs), "s3:CopyObject",
                    f"{src_bucket}/{src_key} -> {dst_bucket}/{dst_key}")


def presign_download(sm: SessionManager, bucket: str, key: str,
                     version_id: str | None = None, expires: int = 900,
                     profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    params: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        params["VersionId"] = version_id
    return aws_call(lambda: s3.generate_presigned_url("get_object", Params=params, ExpiresIn=expires),
                    "s3:GetObject(presign)", f"{bucket}/{key}")


def get_object_stream(sm: SessionManager, bucket: str, key: str,
                      version_id: str | None = None, byte_range: str | None = None,
                      profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    kwargs: dict[str, Any] = {"Bucket": bucket, "Key": key}
    if version_id:
        kwargs["VersionId"] = version_id
    if byte_range:
        kwargs["Range"] = byte_range
    return aws_call(lambda: s3.get_object(**kwargs), "s3:GetObject", f"{bucket}/{key}")


def list_multipart_uploads(sm: SessionManager, bucket: str,
                           profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)

    def _list():
        out = []
        paginator = s3.get_paginator("list_multipart_uploads")
        for page in paginator.paginate(Bucket=bucket):
            for u in page.get("Uploads", []):
                out.append({
                    "key": u["Key"], "upload_id": u["UploadId"],
                    "initiated": u["Initiated"].isoformat() if u.get("Initiated") else None,
                    "storage_class": u.get("StorageClass"),
                    "initiator": (u.get("Initiator") or {}).get("DisplayName"),
                })
        return out

    return aws_call(_list, "s3:ListMultipartUploads", bucket)


def abort_multipart_upload(sm: SessionManager, bucket: str, key: str, upload_id: str,
                           profile: str | None = None) -> AwsResult:
    s3 = sm.s3_for_bucket(bucket, profile)
    return aws_call(lambda: s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id),
                    "s3:AbortMultipartUpload", f"{bucket}/{key}")

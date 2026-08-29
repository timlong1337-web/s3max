"""Object-level JSON API: browsing, detail, versions, mutations, uploads."""

from __future__ import annotations

import re

from flask import Blueprint, Response, jsonify, request

from ..aws import glacier as aws_glacier
from ..aws import object_lock as aws_object_lock
from ..aws import objects as aws_objects
from ..aws import versions as aws_versions
from ..database.models import AuditStore
from .helpers import (aws_response, body, db, engine, json_error, profile_key,
                      require_fields, sm)

api_objects_bp = Blueprint("api_objects", __name__, url_prefix="/api")


def _audit(op: str, resource: str, ok: bool, **details):
    AuditStore(db()).record(op, resource=resource, result="ok" if ok else "error",
                            profile=profile_key(), details=details or None)


# ------------------------------------------------------------- browsing -----

@api_objects_bp.get("/bucket/<bucket>/objects")
def list_objects(bucket):
    prefix = request.args.get("prefix", "")
    token = request.args.get("token") or None
    delimiter = request.args.get("delimiter", "/")
    try:
        max_keys = min(int(request.args.get("limit", 100)), 1000)
    except ValueError:
        max_keys = 100
    res = aws_objects.list_objects_page(sm(), bucket, prefix=prefix, delimiter=delimiter,
                                        token=token, max_keys=max_keys)
    if not res.ok:
        return aws_response(res)
    data = res.data

    # server-side post-filters (applied within the fetched page)
    flt_regex = request.args.get("regex")
    flt_wild = request.args.get("wildcard")
    flt_class = request.args.get("storage_class")
    min_size = request.args.get("min_size", type=int)
    max_size = request.args.get("max_size", type=int)
    after = request.args.get("modified_after")
    before = request.args.get("modified_before")
    objs = data["objects"]
    if flt_regex:
        try:
            rx = re.compile(flt_regex)
            objs = [o for o in objs if rx.search(o["key"])]
        except re.error:
            return json_error(f"Invalid regex: {flt_regex}")
    if flt_wild:
        import fnmatch
        objs = [o for o in objs if fnmatch.fnmatch(o["key"], flt_wild)]
    if flt_class:
        objs = [o for o in objs if o["storage_class"] == flt_class]
    if min_size is not None:
        objs = [o for o in objs if o["size"] >= min_size]
    if max_size is not None:
        objs = [o for o in objs if o["size"] <= max_size]
    if after:
        objs = [o for o in objs if (o["last_modified"] or "") >= after]
    if before:
        objs = [o for o in objs if (o["last_modified"] or "") <= before]
    data["objects"] = objs
    return jsonify({"ok": True, "data": data})


@api_objects_bp.get("/object")
def object_detail():
    bucket = request.args.get("bucket")
    key = request.args.get("key")
    if not bucket or not key:
        return json_error("bucket and key query parameters are required")
    version = request.args.get("version") or None
    s = sm()
    head = aws_objects.head_object(s, bucket, key, version)
    if not head.ok:
        return aws_response(head)
    out = {"ok": True, "data": head.data}
    tags = aws_objects.get_object_tagging(s, bucket, key, version)
    out["tags"] = tags.to_dict()
    if head.data.get("storage_class") in aws_glacier.ARCHIVE_CLASSES or head.data.get("restore"):
        out["restore_status"] = aws_glacier.parse_restore_header(head.data.get("restore"))
    lock_cfg = aws_object_lock.get_object_lock_configuration(s, bucket)
    if lock_cfg.ok and lock_cfg.data and lock_cfg.data.get("enabled"):
        out["retention"] = aws_object_lock.get_object_retention(s, bucket, key, version).to_dict()
        out["legal_hold"] = aws_object_lock.get_object_legal_hold(s, bucket, key, version).to_dict()
    attrs = aws_objects.get_object_attributes(s, bucket, key, version)
    if attrs.ok and attrs.data:
        meta = attrs.data
        out["attributes"] = {
            "checksum": meta.get("Checksum"),
            "checksum_type": (meta.get("Checksum") or {}).get("ChecksumType"),
            "parts": (meta.get("ObjectParts") or {}).get("TotalPartsCount"),
            "object_size": meta.get("ObjectSize"),
        }
    return jsonify(out)


@api_objects_bp.get("/object/download")
def object_download():
    bucket = request.args.get("bucket")
    key = request.args.get("key")
    if not bucket or not key:
        return json_error("bucket and key are required")
    version = request.args.get("version") or None
    res = aws_objects.presign_download(sm(), bucket, key, version)
    _audit("object.download", f"{bucket}/{key}", res.ok)
    if not res.ok:
        return aws_response(res)
    return jsonify({"ok": True, "url": res.data, "expires_in": 900})


@api_objects_bp.get("/object/preview")
def object_preview():
    """Stream the first N bytes for text-ish preview."""
    bucket = request.args.get("bucket")
    key = request.args.get("key")
    if not bucket or not key:
        return json_error("bucket and key are required")
    version = request.args.get("version") or None
    limit = min(int(request.args.get("bytes", 65536)), 262144)
    res = aws_objects.get_object_stream(sm(), bucket, key, version,
                                        byte_range=f"bytes=0-{limit - 1}")
    if not res.ok:
        return aws_response(res)
    data = res.data["Body"].read(limit)
    res.data["Body"].close()
    printable = sum(1 for b in data[:4096] if 32 <= b < 127 or b in (9, 10, 13))
    is_text = len(data) == 0 or printable / max(len(data[:4096]), 1) > 0.85
    return jsonify({"ok": True, "is_text": is_text,
                    "content": data.decode("utf-8", "replace") if is_text else None,
                    "bytes": len(data),
                    "content_type": res.data.get("ContentType")})


# ------------------------------------------------------------ mutations -----

@api_objects_bp.post("/object/upload")
def object_upload():
    bucket = request.args.get("bucket") or request.form.get("bucket")
    prefix = request.args.get("prefix", request.form.get("prefix", ""))
    if not bucket:
        return json_error("bucket is required")
    file = request.files.get("file")
    if file is None:
        return json_error("multipart form field 'file' is required")
    key = prefix + (request.form.get("key") or file.filename or "upload.bin")
    s3 = sm().s3_for_bucket(bucket)
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        s3.upload_fileobj(file.stream, bucket, key)  # streams multipart automatically
    except (ClientError, BotoCoreError) as exc:
        _audit("object.upload", f"{bucket}/{key}", False, error=str(exc))
        return json_error(f"Upload failed: {exc}", 502)
    _audit("object.upload", f"{bucket}/{key}", True)
    return jsonify({"ok": True, "bucket": bucket, "key": key})


@api_objects_bp.post("/object/copy")
def object_copy():
    data = body()
    err = require_fields(data, "src_bucket", "src_key", "dst_bucket", "dst_key")
    if err:
        return err
    res = aws_objects.copy_object(
        sm(), data["src_bucket"], data["src_key"], data["dst_bucket"], data["dst_key"],
        src_version=data.get("src_version"), storage_class=data.get("storage_class"))
    _audit("object.copy", f"{data['src_bucket']}/{data['src_key']} -> "
                          f"{data['dst_bucket']}/{data['dst_key']}", res.ok)
    return aws_response(res)


@api_objects_bp.post("/object/move")
def object_move():
    data = body()
    err = require_fields(data, "src_bucket", "src_key", "dst_bucket", "dst_key")
    if err:
        return err
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True,
                        "preview": {"copy_to": f"{data['dst_bucket']}/{data['dst_key']}",
                                    "then_delete": f"{data['src_bucket']}/{data['src_key']}"},
                        "requires_confirmation": True})
    res = aws_objects.copy_object(sm(), data["src_bucket"], data["src_key"],
                                  data["dst_bucket"], data["dst_key"])
    if not res.ok:
        return aws_response(res)
    del_res = aws_objects.delete_object(sm(), data["src_bucket"], data["src_key"])
    _audit("object.move", f"{data['src_bucket']}/{data['src_key']} -> "
                          f"{data['dst_bucket']}/{data['dst_key']}", del_res.ok)
    return aws_response(del_res)


@api_objects_bp.post("/object/delete")
def object_delete():
    data = body()
    bucket = data.get("bucket")
    items = data.get("items") or ([{"key": data.get("key"),
                                    "version_id": data.get("version_id")}]
                                  if data.get("key") else [])
    if not bucket or not items:
        return json_error("bucket and key (or items[]) are required")
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "affected": len(items),
                        "items": items[:50], "requires_confirmation": True,
                        "warning": "Versioned buckets add delete markers; unversioned deletes "
                                   "are permanent."})
    if len(items) == 1 and not items[0].get("version_id"):
        res = aws_objects.delete_object(sm(), bucket, items[0]["key"])
        _audit("object.delete", f"{bucket}/{items[0]['key']}", res.ok, count=1)
        return aws_response(res)
    res = aws_objects.delete_objects_batch(sm(), bucket, items)
    _audit("object.delete.batch", bucket, res.ok, count=len(items))
    return aws_response(res)


@api_objects_bp.post("/object/restore")
def object_restore():
    data = body()
    err = require_fields(data, "bucket", "key")
    if err:
        return err
    res = aws_glacier.restore_object(
        sm(), data["bucket"], data["key"], days=int(data.get("days", 7)),
        tier=data.get("tier", "Standard"), version_id=data.get("version_id"))
    _audit("object.restore", f"{data['bucket']}/{data['key']}", res.ok,
           tier=data.get("tier", "Standard"))
    return aws_response(res)


@api_objects_bp.post("/object/storage-class")
def object_change_class():
    data = body()
    err = require_fields(data, "bucket", "key", "storage_class")
    if err:
        return err
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "preview": {"key": data["key"],
                                    "new_storage_class": data["storage_class"],
                                    "method": "self-copy (creates new version on versioned buckets)"}})
    res = aws_objects.copy_object(sm(), data["bucket"], data["key"], data["bucket"], data["key"],
                                  storage_class=data["storage_class"])
    _audit("object.storage_class", f"{data['bucket']}/{data['key']}", res.ok,
           storage_class=data["storage_class"])
    return aws_response(res)


@api_objects_bp.put("/object/tags")
def object_put_tags():
    data = body()
    err = require_fields(data, "bucket", "key")
    if err:
        return err
    if not isinstance(data.get("tags"), dict):
        return json_error("Body must include a 'tags' object")
    res = aws_objects.put_object_tagging(sm(), data["bucket"], data["key"], data["tags"],
                                         data.get("version_id"))
    _audit("object.tags.update", f"{data['bucket']}/{data['key']}", res.ok)
    return aws_response(res)


@api_objects_bp.put("/object/metadata")
def object_put_metadata():
    data = body()
    err = require_fields(data, "bucket", "key")
    if err:
        return err
    if not isinstance(data.get("metadata"), dict):
        return json_error("Body must include a 'metadata' object")
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "warning": "Metadata replacement rewrites the object via self-copy; all "
                                   "existing user metadata is replaced by the supplied set."})
    res = aws_objects.copy_object(sm(), data["bucket"], data["key"], data["bucket"], data["key"],
                                  metadata=data["metadata"], metadata_directive="REPLACE")
    _audit("object.metadata.replace", f"{data['bucket']}/{data['key']}", res.ok)
    return aws_response(res)


# -------------------------------------------------------------- versions ----

@api_objects_bp.get("/bucket/<bucket>/versions")
def list_versions(bucket):
    prefix = request.args.get("prefix", "")
    res = aws_versions.list_versions_page(
        sm(), bucket, prefix=prefix,
        key_marker=request.args.get("key_marker") or None,
        version_marker=request.args.get("version_marker") or None,
        max_keys=min(int(request.args.get("limit", 200)), 1000))
    return aws_response(res)


@api_objects_bp.post("/version/restore")
def version_restore():
    data = body()
    err = require_fields(data, "bucket", "key", "version_id")
    if err:
        return err
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "preview": {"action": "copy version over current",
                                    "key": data["key"], "version_id": data["version_id"]}})
    res = aws_versions.restore_version_as_current(sm(), data["bucket"], data["key"],
                                                  data["version_id"])
    _audit("version.restore", f"{data['bucket']}/{data['key']}@{data['version_id']}", res.ok)
    return aws_response(res)


@api_objects_bp.post("/version/undelete")
def version_undelete():
    data = body()
    err = require_fields(data, "bucket", "key", "version_id")
    if err:
        return err
    if not data.get("confirm"):
        return jsonify({"ok": True, "dry_run": True, "requires_confirmation": True,
                        "preview": {"action": "remove delete marker", "key": data["key"],
                                    "marker_version": data["version_id"]}})
    res = aws_versions.remove_delete_marker(sm(), data["bucket"], data["key"],
                                            data["version_id"])
    _audit("version.undelete", f"{data['bucket']}/{data['key']}", res.ok)
    return aws_response(res)


# ------------------------------------------------- multipart housekeeping ---

@api_objects_bp.get("/bucket/<bucket>/multipart-uploads")
def multipart_uploads(bucket):
    return aws_response(aws_objects.list_multipart_uploads(sm(), bucket))


@api_objects_bp.post("/bucket/<bucket>/multipart-cleanup")
def multipart_cleanup(bucket):
    data = body()
    dry_run = not data.get("confirm")
    job_id = engine().submit(
        "mpu_cleanup",
        f"{'Preview' if dry_run else 'Abort'} abandoned uploads — {bucket}",
        profile=profile_key(),
        params={"profile": profile_key(), "bucket": bucket,
                "older_than_days": int(data.get("older_than_days", 7)), "dry_run": dry_run})
    _audit("bucket.mpu_cleanup", bucket, True, dry_run=dry_run)
    return jsonify({"ok": True, "job_id": job_id, "dry_run": dry_run}), 202

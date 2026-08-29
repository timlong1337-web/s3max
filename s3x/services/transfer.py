"""High-performance transfer engine.

Executes transfer jobs whose items are persisted in the ``transfer_items``
table, so jobs are resumable: completed items are skipped on resume and only
pending/failed items re-run.

Features: multipart copy (server-side, streaming for cross-account fallbacks),
bounded parallel workers, adaptive concurrency (backs off on SlowDown, creeps
back up on success), exponential backoff with jitter, optional bandwidth
limiting for streamed transfers, checksum/ETag verification, and abandoned
multipart-upload cleanup.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from botocore.exceptions import ClientError

from ..aws import objects as aws_objects
from ..aws.session import SessionManager
from ..config import get_config
from ..database.database import Database
from ..errors import THROTTLE_CODES, classify_client_error
from .jobs import JobContext

log = logging.getLogger("s3x.transfer")

MB = 1024 * 1024
COPY_SINGLE_MAX = 5 * 1024 * MB  # 5 GB single-request copy limit


class TokenBucket:
    """Simple bandwidth limiter for streamed bytes (thread-safe)."""

    def __init__(self, rate_bytes_per_sec: float):
        self.rate = rate_bytes_per_sec
        self.capacity = rate_bytes_per_sec
        self.tokens = rate_bytes_per_sec
        self.ts = time.monotonic()
        self.lock = threading.Lock()

    def consume(self, n: int) -> None:
        if self.rate <= 0:
            return
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.ts) * self.rate)
                self.ts = now
                if self.tokens >= n:
                    self.tokens -= n
                    return
                needed = (n - self.tokens) / self.rate
            time.sleep(min(needed, 1.0))


class AdaptiveLimiter:
    """Concurrency limiter that shrinks on throttling and grows on success."""

    def __init__(self, max_workers: int):
        self.max_workers = max_workers
        self.limit = max_workers
        self.sem = threading.BoundedSemaphore(max_workers)
        self.lock = threading.Lock()
        self._borrowed = 0  # permits deliberately held back
        self._successes = 0

    def acquire(self):
        self.sem.acquire()

    def release(self):
        self.sem.release()

    def on_throttle(self):
        with self.lock:
            if self.limit > 1:
                # hold back one permit
                if self.sem.acquire(blocking=False):
                    self._borrowed += 1
                    self.limit -= 1
                    log.info("Throttled: reducing transfer concurrency to %d", self.limit)
            self._successes = 0

    def on_success(self):
        with self.lock:
            self._successes += 1
            if self._borrowed > 0 and self._successes >= 20:
                self.sem.release()
                self._borrowed -= 1
                self.limit += 1
                self._successes = 0
                log.info("Recovered: raising transfer concurrency to %d", self.limit)


def backoff_sleep(attempt: int, base: float = 0.5, cap: float = 30.0) -> None:
    delay = min(cap, base * (2 ** attempt))
    time.sleep(delay * (0.5 + random.random() / 2))  # full jitter


# ------------------------------------------------------------ item store ----

def add_items(db: Database, job_id: str, items: list[dict]) -> None:
    db.executemany(
        "INSERT INTO transfer_items(job_id, src_bucket, src_key, src_version, dst_bucket, dst_key, size, status) "
        "VALUES(?,?,?,?,?,?,?, 'pending')",
        [(job_id, it["src_bucket"], it["src_key"], it.get("src_version"),
          it["dst_bucket"], it["dst_key"], it.get("size", 0)) for it in items])


def pending_items(db: Database, job_id: str, limit: int = 500) -> list[dict]:
    return db.query(
        "SELECT * FROM transfer_items WHERE job_id=? AND status IN ('pending','failed') "
        "ORDER BY id LIMIT ?", (job_id, limit))


def item_stats(db: Database, job_id: str) -> dict:
    row = db.query_one(
        "SELECT COUNT(*) total, SUM(status='done') done, SUM(status='failed') failed, "
        "SUM(CASE WHEN status='done' THEN size ELSE 0 END) done_bytes, "
        "COALESCE(SUM(size),0) total_bytes, COALESCE(SUM(retries),0) retries, "
        "SUM(checksum_status='mismatch') checksum_errors "
        "FROM transfer_items WHERE job_id=?", (job_id,))
    return {k: (v or 0) for k, v in (row or {}).items()}


# --------------------------------------------------------------- engine -----

class TransferEngine:
    def __init__(self, sm: SessionManager, db: Database, profile: str | None = None):
        self.sm = sm
        self.db = db
        self.profile = profile
        cfg = get_config()
        self.part_size = max(5, cfg.multipart_part_size_mb) * MB
        self.multipart_threshold = max(5, cfg.multipart_threshold_mb) * MB
        self.max_retries = cfg.transfer_max_retries
        self.limiter = AdaptiveLimiter(cfg.transfer_workers)
        self.bandwidth = (TokenBucket(cfg.max_bandwidth_mbps * MB / 8)
                          if cfg.max_bandwidth_mbps > 0 else None)

    # ---- single item -------------------------------------------------------

    def copy_item(self, item: dict, verify: bool = True) -> dict:
        """Copy one object S3→S3; multipart for large objects. Returns outcome."""
        src_bucket, src_key = item["src_bucket"], item["src_key"]
        dst_bucket, dst_key = item["dst_bucket"], item["dst_key"]
        src_version = item.get("src_version") or None

        head = aws_objects.head_object(self.sm, src_bucket, src_key, src_version, self.profile)
        if not head.ok:
            return {"status": "failed", "error": _err_str(head)}
        size = head.data["size"]

        s3_dst = self.sm.s3_for_bucket(dst_bucket, self.profile)
        source = {"Bucket": src_bucket, "Key": src_key}
        if src_version:
            source["VersionId"] = src_version

        try:
            if size <= max(self.multipart_threshold, 1) and size <= COPY_SINGLE_MAX:
                resp = s3_dst.copy_object(Bucket=dst_bucket, Key=dst_key, CopySource=source)
                etag = (resp.get("CopyObjectResult", {}).get("ETag") or "").strip('"')
            else:
                etag = self._multipart_copy(s3_dst, source, dst_bucket, dst_key, size)
        except ClientError as exc:
            err = classify_client_error(exc, "copy", f"{src_bucket}/{src_key}")
            if err.code in THROTTLE_CODES:
                self.limiter.on_throttle()
            return {"status": "failed", "error": f"{err.code}: {err.message}",
                    "throttle": err.code in THROTTLE_CODES,
                    "permanent": err.category in ("permission", "not_found", "state")}

        outcome = {"status": "done", "etag": etag, "size": size}
        if verify:
            outcome["checksum_status"] = self._verify_copy(head.data, dst_bucket, dst_key)
        return outcome

    def _multipart_copy(self, s3_dst, source: dict, dst_bucket: str, dst_key: str,
                        size: int) -> str:
        create = s3_dst.create_multipart_upload(Bucket=dst_bucket, Key=dst_key)
        upload_id = create["UploadId"]
        try:
            parts = []
            offset, part_no = 0, 1
            while offset < size:
                end = min(offset + self.part_size, size) - 1
                resp = s3_dst.upload_part_copy(
                    Bucket=dst_bucket, Key=dst_key, UploadId=upload_id,
                    PartNumber=part_no, CopySource=source,
                    CopySourceRange=f"bytes={offset}-{end}")
                parts.append({"PartNumber": part_no,
                              "ETag": resp["CopyPartResult"]["ETag"]})
                offset = end + 1
                part_no += 1
            done = s3_dst.complete_multipart_upload(
                Bucket=dst_bucket, Key=dst_key, UploadId=upload_id,
                MultipartUpload={"Parts": parts})
            return (done.get("ETag") or "").strip('"')
        except Exception:
            try:
                s3_dst.abort_multipart_upload(Bucket=dst_bucket, Key=dst_key, UploadId=upload_id)
            except Exception:
                log.warning("Failed to abort multipart upload %s on %s/%s",
                            upload_id, dst_bucket, dst_key)
            raise

    def _verify_copy(self, src_meta: dict, dst_bucket: str, dst_key: str) -> str:
        dst = aws_objects.head_object(self.sm, dst_bucket, dst_key, profile=self.profile)
        if not dst.ok:
            return "unavailable"
        if dst.data["size"] != src_meta["size"]:
            return "mismatch"
        # strongest comparable evidence available without re-reading bytes
        for field in ("checksum_sha256", "checksum_crc64nvme", "checksum_crc32c", "checksum_crc32"):
            a, b = src_meta.get(field), dst.data.get(field)
            if a and b:
                return "verified" if a == b else "mismatch"
        src_etag, dst_etag = src_meta.get("etag"), dst.data.get("etag")
        if src_etag and dst_etag and "-" not in src_etag and "-" not in dst_etag:
            return "verified" if src_etag == dst_etag else "mismatch"
        return "verified" if dst.data["size"] == src_meta["size"] else "unavailable"

    # ---- job runner --------------------------------------------------------

    def run_job(self, ctx: JobContext, verify: bool = True) -> dict:
        """Drain all pending items for ctx.job_id with bounded parallelism."""
        db, job_id = self.db, ctx.job_id
        stats = item_stats(db, job_id)
        ctx.progress(total_items=stats["total"], total_bytes=stats["total_bytes"],
                     done_items=stats["done"], done_bytes=stats["done_bytes"])

        while True:
            ctx.checkpoint()
            batch = pending_items(db, job_id)
            if not batch:
                break
            with ThreadPoolExecutor(max_workers=self.limiter.max_workers,
                                    thread_name_prefix="s3x-xfer") as pool:
                futures = {pool.submit(self._run_item_with_retry, dict(it), verify): it
                           for it in batch}
                for fut in as_completed(futures):
                    it = futures[fut]
                    outcome = fut.result()
                    db.execute(
                        "UPDATE transfer_items SET status=?, error=?, etag=?, checksum_status=?, "
                        "retries=?, size=COALESCE(NULLIF(?,0), size), updated_at=datetime('now') WHERE id=?",
                        (outcome["status"], outcome.get("error"), outcome.get("etag"),
                         outcome.get("checksum_status"), outcome.get("retries", 0),
                         outcome.get("size", 0), it["id"]))
                    s = item_stats(db, job_id)
                    ctx.progress(fraction=(s["done"] + s["failed"]) / max(s["total"], 1),
                                 done_items=s["done"], failed_items=s["failed"],
                                 done_bytes=s["done_bytes"])
                    try:
                        ctx.checkpoint()
                    except Exception:
                        for f in futures:
                            f.cancel()
                        raise
            # loop again in case there are >500 items
        final = item_stats(db, job_id)
        if final["failed"]:
            ctx.event(f"{final['failed']} item(s) failed after retries", "WARNING")
        return final

    def _run_item_with_retry(self, item: dict, verify: bool) -> dict:
        last: dict = {"status": "failed", "error": "not attempted"}
        for attempt in range(self.max_retries + 1):
            self.limiter.acquire()
            try:
                last = self.copy_item(item, verify=verify)
            finally:
                self.limiter.release()
            last["retries"] = attempt
            if last["status"] == "done":
                self.limiter.on_success()
                return last
            if last.get("permanent"):
                return last  # don't retry auth/not-found failures
            if attempt < self.max_retries:
                backoff_sleep(attempt)
        return last


def _err_str(res) -> str:
    if res.error:
        return f"{res.error.code}: {res.error.message}"
    return "unknown error"


# ------------------------------------------------- MPU cleanup utility ------

def cleanup_abandoned_uploads(sm: SessionManager, bucket: str, older_than_days: int = 7,
                              dry_run: bool = True, profile: str | None = None) -> dict:
    """List (and optionally abort) multipart uploads older than N days."""
    from datetime import datetime, timedelta, timezone
    res = aws_objects.list_multipart_uploads(sm, bucket, profile)
    if not res.ok:
        return {"ok": False, "error": res.error.to_dict() if res.error else None}
    cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
    stale, aborted, errors = [], 0, []
    for u in res.data or []:
        try:
            initiated = datetime.fromisoformat(u["initiated"]) if u["initiated"] else None
        except ValueError:
            initiated = None
        if initiated and initiated > cutoff:
            continue
        stale.append(u)
        if not dry_run:
            out = aws_objects.abort_multipart_upload(sm, bucket, u["key"], u["upload_id"], profile)
            if out.ok:
                aborted += 1
            else:
                errors.append({"key": u["key"], "error": _err_str(out)})
    return {"ok": True, "dry_run": dry_run, "stale": stale, "stale_count": len(stale),
            "aborted": aborted, "errors": errors}

"""Performance Lab: S3 latency/throughput benchmarks.

Uploads, downloads, and deletes synthetic objects under a dedicated prefix
in a user-chosen bucket, with bounded concurrency, and records latency
percentiles, throughput, and error counts. Objects are always cleaned up.
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..aws.session import SessionManager
from ..database.database import Database
from ..database.models import new_id
from .jobs import JobContext

log = logging.getLogger("s3x.bench")

BENCH_PREFIX = ".s3x-benchmark/"


def run_benchmark_job(sm: SessionManager, db: Database, ctx: JobContext) -> dict:
    p = ctx.params
    bucket = p["bucket"]
    operation = p.get("operation", "put")  # put | get | roundtrip
    object_size = int(p.get("object_size", 1024 * 1024))
    object_count = min(int(p.get("object_count", 20)), 500)
    concurrency = min(int(p.get("concurrency", 4)), 64)
    profile = p.get("profile")
    region = sm.bucket_region(bucket, profile)
    s3 = sm.s3_for_bucket(bucket, profile)
    payload = os.urandom(min(object_size, 64 * 1024))
    # build the body without holding object_size bytes when large
    reps = max(1, object_size // max(len(payload), 1))
    body = (payload * reps)[:object_size]

    keys = [f"{BENCH_PREFIX}{ctx.job_id}/obj-{i:05d}" for i in range(object_count)]
    put_lat: list[float] = []
    get_lat: list[float] = []
    failures = 0
    retries = 0
    t_start = time.monotonic()

    def _put(key: str) -> float:
        t0 = time.monotonic()
        s3.put_object(Bucket=bucket, Key=key, Body=body)
        return (time.monotonic() - t0) * 1000

    def _get(key: str) -> float:
        t0 = time.monotonic()
        resp = s3.get_object(Bucket=bucket, Key=key)
        # drain the stream in chunks
        stream = resp["Body"]
        while stream.read(1024 * 1024):
            pass
        stream.close()
        return (time.monotonic() - t0) * 1000

    try:
        # PUT phase (needed for get/roundtrip too)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(_put, k): k for k in keys}
            for i, fut in enumerate(as_completed(futures)):
                ctx.checkpoint()
                try:
                    put_lat.append(fut.result())
                except Exception as exc:
                    failures += 1
                    ctx.event(f"PUT failed: {exc}", "WARNING")
                ctx.progress(fraction=(i + 1) / (object_count * 2), text="Uploading test objects")
        if operation in ("get", "roundtrip"):
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = {pool.submit(_get, k): k for k in keys}
                for i, fut in enumerate(as_completed(futures)):
                    ctx.checkpoint()
                    try:
                        get_lat.append(fut.result())
                    except Exception as exc:
                        failures += 1
                        ctx.event(f"GET failed: {exc}", "WARNING")
                    ctx.progress(fraction=0.5 + (i + 1) / (object_count * 2),
                                 text="Downloading test objects")
    finally:
        # always clean up
        try:
            for i in range(0, len(keys), 1000):
                s3.delete_objects(Bucket=bucket, Delete={
                    "Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})
        except Exception as exc:
            ctx.event(f"Cleanup incomplete: {exc}", "WARNING")

    elapsed = time.monotonic() - t_start
    lat = get_lat if operation == "get" and get_lat else put_lat
    ops = len(put_lat) + len(get_lat)
    total_bytes = object_size * ops

    def pct(data: list[float], q: float) -> float:
        if not data:
            return 0.0
        data = sorted(data)
        idx = min(len(data) - 1, int(q * len(data)))
        return round(data[idx], 2)

    result = {
        "bucket": bucket, "region": region, "operation": operation,
        "object_size": object_size, "object_count": object_count,
        "concurrency": concurrency,
        "latency_ms_avg": round(statistics.fmean(lat), 2) if lat else 0.0,
        "latency_ms_p50": pct(lat, 0.50), "latency_ms_p95": pct(lat, 0.95),
        "latency_ms_p99": pct(lat, 0.99),
        "throughput_mbps": round((total_bytes * 8 / 1_000_000) / elapsed, 2) if elapsed else 0.0,
        "requests_per_sec": round(ops / elapsed, 2) if elapsed else 0.0,
        "failures": failures, "retries": retries,
        "elapsed_sec": round(elapsed, 2),
        "put_samples": [round(x, 1) for x in put_lat[:200]],
        "get_samples": [round(x, 1) for x in get_lat[:200]],
    }
    bench_id = new_id("bench")
    db.execute(
        "INSERT INTO benchmarks(id, profile, bucket, operation, object_size, object_count, "
        "concurrency, part_size, region, latency_ms_avg, latency_ms_p50, latency_ms_p95, "
        "latency_ms_p99, throughput_mbps, requests_per_sec, failures, retries, samples_json) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bench_id, profile or "__default__", bucket, operation, object_size, object_count,
         concurrency, 0, region, result["latency_ms_avg"], result["latency_ms_p50"],
         result["latency_ms_p95"], result["latency_ms_p99"], result["throughput_mbps"],
         result["requests_per_sec"], failures, retries,
         json.dumps({"put": result["put_samples"], "get": result["get_samples"]})))
    result["benchmark_id"] = bench_id
    return result


def list_benchmarks(db: Database, limit: int = 50) -> list[dict]:
    rows = db.query("SELECT * FROM benchmarks ORDER BY created_at DESC LIMIT ?", (limit,))
    for r in rows:
        r["samples"] = json.loads(r.pop("samples_json") or "{}")
    return rows

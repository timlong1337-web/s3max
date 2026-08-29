"""Checksum engine.

Computes S3-compatible checksums locally (streaming, constant memory):
CRC32, CRC32C, CRC64NVME, SHA1, SHA256, plus single-part and multipart ETags.
CRC32C and CRC64NVME are pure-Python table implementations (stdlib-only).
Verification compares locally computed values with S3-reported checksums
(HeadObject / GetObjectAttributes) and reports Verified / Mismatch /
Unavailable per algorithm.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from typing import BinaryIO, Iterable

CHUNK = 1024 * 1024

# ---------------------------------------------------------------- CRC32C ----

_CRC32C_POLY = 0x82F63B78  # reflected Castagnoli


def _make_table(poly: int) -> list[int]:
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
        table.append(crc)
    return table


_CRC32C_TABLE = _make_table(_CRC32C_POLY)


def crc32c(data: bytes, crc: int = 0) -> int:
    crc ^= 0xFFFFFFFF
    for b in data:
        crc = _CRC32C_TABLE[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


# ------------------------------------------------------------- CRC64NVME ----

_CRC64_POLY = 0x9A6C9329AC4BC9B5  # reflected NVMe polynomial


def _make_table64(poly: int) -> list[int]:
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
        table.append(crc)
    return table


_CRC64_TABLE = _make_table64(_CRC64_POLY)


def crc64nvme(data: bytes, crc: int = 0) -> int:
    crc ^= 0xFFFFFFFFFFFFFFFF
    for b in data:
        crc = _CRC64_TABLE[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFFFFFFFFFF


# ---------------------------------------------------------- streaming API ---

ALGORITHMS = ("CRC32", "CRC32C", "CRC64NVME", "SHA1", "SHA256", "MD5")


class MultiHasher:
    """Compute several checksums in one pass over a stream."""

    def __init__(self, algorithms: Iterable[str] = ALGORITHMS):
        self.algorithms = [a.upper() for a in algorithms]
        self._crc32 = 0
        self._crc32c = 0
        self._crc64 = 0
        self._sha1 = hashlib.sha1() if "SHA1" in self.algorithms else None
        self._sha256 = hashlib.sha256() if "SHA256" in self.algorithms else None
        self._md5 = hashlib.md5() if "MD5" in self.algorithms else None
        self.size = 0

    def update(self, data: bytes) -> None:
        self.size += len(data)
        if "CRC32" in self.algorithms:
            self._crc32 = zlib.crc32(data, self._crc32)
        if "CRC32C" in self.algorithms:
            self._crc32c = crc32c(data, self._crc32c)
        if "CRC64NVME" in self.algorithms:
            self._crc64 = crc64nvme(data, self._crc64)
        if self._sha1:
            self._sha1.update(data)
        if self._sha256:
            self._sha256.update(data)
        if self._md5:
            self._md5.update(data)

    def digests(self) -> dict[str, str]:
        """S3-style values: CRCs and SHAs base64-encoded, MD5/ETag hex."""
        out: dict[str, str] = {}
        if "CRC32" in self.algorithms:
            out["CRC32"] = base64.b64encode(struct.pack(">I", self._crc32 & 0xFFFFFFFF)).decode()
        if "CRC32C" in self.algorithms:
            out["CRC32C"] = base64.b64encode(struct.pack(">I", self._crc32c & 0xFFFFFFFF)).decode()
        if "CRC64NVME" in self.algorithms:
            out["CRC64NVME"] = base64.b64encode(struct.pack(">Q", self._crc64)).decode()
        if self._sha1:
            out["SHA1"] = base64.b64encode(self._sha1.digest()).decode()
        if self._sha256:
            out["SHA256"] = base64.b64encode(self._sha256.digest()).decode()
        if self._md5:
            out["MD5"] = self._md5.hexdigest()
        return out


def hash_stream(stream: BinaryIO, algorithms: Iterable[str] = ALGORITHMS,
                chunk_size: int = CHUNK, progress_cb=None) -> dict[str, str]:
    hasher = MultiHasher(algorithms)
    while True:
        data = stream.read(chunk_size)
        if not data:
            break
        hasher.update(data)
        if progress_cb:
            progress_cb(hasher.size)
    return hasher.digests()


def multipart_etag(part_md5s_hex: list[str]) -> str:
    """S3 multipart ETag: md5(concat(binary part md5s)) + '-' + part count."""
    binary = b"".join(bytes.fromhex(h) for h in part_md5s_hex)
    return f"{hashlib.md5(binary).hexdigest()}-{len(part_md5s_hex)}"


def etag_is_multipart(etag: str) -> bool:
    return "-" in (etag or "")


# ----------------------------------------------------------- verification ---

def verify_object(sm, bucket: str, key: str, version_id: str | None = None,
                  algorithms: Iterable[str] = ("CRC32", "CRC32C", "CRC64NVME", "SHA1", "SHA256"),
                  profile: str | None = None, max_bytes: int | None = None,
                  progress_cb=None) -> dict:
    """Download the object (streaming) and compare computed checksums with
    everything S3 reports. Returns a per-algorithm verdict table."""
    from ..aws import objects as aws_objects

    head = aws_objects.head_object(sm, bucket, key, version_id, profile)
    if not head.ok:
        return {"ok": False, "error": head.error.to_dict() if head.error else None}
    meta = head.data
    if max_bytes is not None and meta["size"] > max_bytes:
        return {"ok": False, "error": {"code": "TooLarge",
                                       "message": f"Object is {meta['size']} bytes; verification limit is {max_bytes}",
                                       "category": "state"}}
    remote = {
        "CRC32": meta.get("checksum_crc32"),
        "CRC32C": meta.get("checksum_crc32c"),
        "CRC64NVME": meta.get("checksum_crc64nvme"),
        "SHA1": meta.get("checksum_sha1"),
        "SHA256": meta.get("checksum_sha256"),
    }
    body = aws_objects.get_object_stream(sm, bucket, key, version_id, profile=profile)
    if not body.ok:
        return {"ok": False, "error": body.error.to_dict() if body.error else None}

    algo_list = list(dict.fromkeys(list(algorithms) + ["MD5"]))
    stream = body.data["Body"]
    try:
        local = hash_stream(stream, algo_list, progress_cb=progress_cb)
    finally:
        stream.close()

    results = {}
    for algo in algorithms:
        algo = algo.upper()
        remote_val = remote.get(algo)
        local_val = local.get(algo)
        if remote_val is None:
            # Composite (multipart) checksums can't be compared full-object
            status = "unavailable"
        elif "-" in str(remote_val):
            status = "unavailable"
        elif remote_val == local_val:
            status = "verified"
        else:
            status = "mismatch"
        results[algo] = {"status": status, "local": local_val, "remote": remote_val}

    # ETag comparison (only meaningful for non-multipart, non-KMS objects)
    etag = meta.get("etag") or ""
    if etag and not etag_is_multipart(etag) and meta.get("encryption") in ("None", "AES256", None):
        results["ETAG"] = {"status": "verified" if etag == local["MD5"] else "mismatch",
                           "local": local["MD5"], "remote": etag}
    else:
        results["ETAG"] = {"status": "unavailable", "local": local.get("MD5"), "remote": etag,
                           "note": "Multipart or KMS-encrypted ETags are not plain MD5"}

    overall = ("mismatch" if any(r["status"] == "mismatch" for r in results.values())
               else "verified" if any(r["status"] == "verified" for r in results.values())
               else "unavailable")
    return {"ok": True, "bucket": bucket, "key": key, "version_id": version_id,
            "size": meta["size"], "results": results, "overall": overall}

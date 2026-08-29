"""Checksum engine: algorithm vectors, streaming, multipart ETags."""

import base64
import hashlib
import io

from s3x.services.checksum import (MultiHasher, crc32c, crc64nvme, etag_is_multipart,
                                   hash_stream, multipart_etag)

CHECK = b"123456789"


def test_crc32c_vector():
    assert crc32c(CHECK) == 0xE3069283


def test_crc64nvme_vector():
    assert crc64nvme(CHECK) == 0xAE8B14860A799888


def test_crc_incremental_equals_one_shot():
    a = crc32c(b"hello world")
    h = crc32c(b"hello ")
    # incremental via state: crc32c(data, crc) chains raw state
    # (chained usage happens inside MultiHasher; verify via hasher)
    m = MultiHasher(["CRC32C"])
    m.update(b"hello ")
    m.update(b"world")
    one = MultiHasher(["CRC32C"])
    one.update(b"hello world")
    assert m.digests() == one.digests()


def test_multihasher_digests_s3_format():
    m = MultiHasher()
    m.update(b"hello world")
    d = m.digests()
    assert d["MD5"] == hashlib.md5(b"hello world").hexdigest()
    assert d["SHA256"] == base64.b64encode(hashlib.sha256(b"hello world").digest()).decode()
    assert d["SHA1"] == base64.b64encode(hashlib.sha1(b"hello world").digest()).decode()
    # CRC32 of "hello world" = 0x0D4A1185
    assert base64.b64decode(d["CRC32"]).hex() == "0d4a1185"


def test_hash_stream_chunks():
    data = b"x" * (3 * 1024 * 1024 + 17)
    d1 = hash_stream(io.BytesIO(data), ["SHA256"], chunk_size=1024 * 1024)
    assert d1["SHA256"] == base64.b64encode(hashlib.sha256(data).digest()).decode()


def test_multipart_etag():
    p1 = hashlib.md5(b"part1").hexdigest()
    p2 = hashlib.md5(b"part2").hexdigest()
    etag = multipart_etag([p1, p2])
    assert etag.endswith("-2")
    expected = hashlib.md5(bytes.fromhex(p1) + bytes.fromhex(p2)).hexdigest()
    assert etag == f"{expected}-2"


def test_etag_is_multipart():
    assert etag_is_multipart("abc-2")
    assert not etag_is_multipart("abcdef")

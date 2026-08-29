"""Object classification: bucket content profiling from inventory data.

Classifies stored objects by file family (from key extension) so the
dashboard can show what a bucket actually contains — no object content is
ever downloaded for classification.
"""

from __future__ import annotations

from ..database.database import Database

FAMILIES = {
    "images": {"jpg", "jpeg", "png", "gif", "webp", "svg", "bmp", "tiff", "heic", "ico"},
    "video": {"mp4", "mov", "avi", "mkv", "webm", "m4v", "ts", "flv"},
    "audio": {"mp3", "wav", "flac", "aac", "ogg", "m4a"},
    "documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "rtf", "odt"},
    "data": {"csv", "tsv", "json", "jsonl", "xml", "yaml", "yml", "parquet", "avro", "orc"},
    "archives": {"zip", "tar", "gz", "bz2", "xz", "7z", "rar", "zst"},
    "code": {"py", "js", "ts", "java", "go", "rs", "c", "cpp", "h", "sh", "rb", "php", "sql"},
    "logs": {"log"},
    "databases": {"db", "sqlite", "bak", "dump"},
    "disk-images": {"iso", "img", "vmdk", "qcow2", "ova"},
}

_EXT_TO_FAMILY = {ext: fam for fam, exts in FAMILIES.items() for ext in exts}


def classify_key(key: str) -> str:
    base = key.rsplit("/", 1)[-1]
    if "." not in base:
        return "no-extension"
    ext = base.rsplit(".", 1)[-1].lower()
    return _EXT_TO_FAMILY.get(ext, "other")


def classify_run(db: Database, run_id: str, limit: int = 200_000) -> dict:
    """Aggregate family stats over a bounded slice of an inventory run."""
    rows = db.query(
        "SELECT key, size FROM inventory_objects WHERE run_id=? AND is_delete_marker=0 LIMIT ?",
        (run_id, limit))
    stats: dict[str, dict] = {}
    for r in rows:
        fam = classify_key(r["key"])
        entry = stats.setdefault(fam, {"family": fam, "objects": 0, "bytes": 0})
        entry["objects"] += 1
        entry["bytes"] += r["size"] or 0
    out = sorted(stats.values(), key=lambda e: -e["bytes"])
    return {"families": out, "sampled": len(rows), "truncated": len(rows) >= limit}

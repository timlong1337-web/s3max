"""S3X application configuration.

Configuration precedence (highest wins):
  1. Environment variables (S3X_*)
  2. JSON config file (config/config.json, or S3X_CONFIG path)
  3. Built-in defaults

Secrets (AWS keys, tokens) are never read from or written to this file;
credentials always flow through the boto3 provider chain.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "config.json"
DEFAULT_PRICING_PATH = PROJECT_ROOT / "config" / "pricing.json"


@dataclass
class Config:
    # AWS
    default_profile: str | None = None
    default_region: str = "us-east-1"
    max_api_retries: int = 8
    # Database
    database_path: str = str(PROJECT_ROOT / "data" / "s3x.db")
    # Job engine
    job_workers: int = 4
    # Transfer engine
    transfer_workers: int = 8
    multipart_threshold_mb: int = 64
    multipart_part_size_mb: int = 64
    max_bandwidth_mbps: int = 0  # 0 = unlimited
    transfer_max_retries: int = 5
    # Inventory
    inventory_page_size: int = 1000
    inventory_batch_insert: int = 500
    inventory_max_objects: int = 5_000_000
    # Security
    security_score_critical_weight: int = 15
    security_score_high_weight: int = 7
    security_score_medium_weight: int = 3
    security_score_low_weight: int = 1
    # UI
    page_size: int = 50
    # Logging
    log_level: str = "INFO"
    log_file: str = ""
    # Reports
    reports_dir: str = str(PROJECT_ROOT / "reports")
    # Pricing config path (estimates only, user-editable)
    pricing_path: str = str(DEFAULT_PRICING_PATH)

    extras: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_ENV_MAP = {
    "S3X_PROFILE": ("default_profile", str),
    "S3X_REGION": ("default_region", str),
    "S3X_DB_PATH": ("database_path", str),
    "S3X_JOB_WORKERS": ("job_workers", int),
    "S3X_TRANSFER_WORKERS": ("transfer_workers", int),
    "S3X_MULTIPART_THRESHOLD_MB": ("multipart_threshold_mb", int),
    "S3X_MULTIPART_PART_SIZE_MB": ("multipart_part_size_mb", int),
    "S3X_MAX_BANDWIDTH_MBPS": ("max_bandwidth_mbps", int),
    "S3X_LOG_LEVEL": ("log_level", str),
    "S3X_LOG_FILE": ("log_file", str),
    "S3X_REPORTS_DIR": ("reports_dir", str),
    "S3X_PRICING_PATH": ("pricing_path", str),
    "S3X_PAGE_SIZE": ("page_size", int),
}

_lock = threading.Lock()
_config: Config | None = None


def load_config(path: str | os.PathLike | None = None) -> Config:
    """Load configuration from file + environment. Cached after first call."""
    global _config
    with _lock:
        if _config is not None and path is None:
            return _config
        cfg = Config()
        cfg_path = Path(path or os.environ.get("S3X_CONFIG", DEFAULT_CONFIG_PATH))
        if cfg_path.exists():
            try:
                data = json.loads(cfg_path.read_text())
                for key, value in data.items():
                    if hasattr(cfg, key) and key != "extras":
                        setattr(cfg, key, value)
                    else:
                        cfg.extras[key] = value
            except (json.JSONDecodeError, OSError) as exc:
                raise RuntimeError(f"Invalid config file {cfg_path}: {exc}") from exc
        for env, (attr, cast) in _ENV_MAP.items():
            raw = os.environ.get(env)
            if raw is not None and raw != "":
                try:
                    setattr(cfg, attr, cast(raw))
                except ValueError:
                    pass
        _config = cfg
        return cfg


def get_config() -> Config:
    return load_config()


def reset_config() -> None:
    """Testing hook: force config re-load."""
    global _config
    with _lock:
        _config = None

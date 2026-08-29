"""AWS session and client management.

One ``SessionManager`` per process. It resolves credentials strictly through
the boto3 provider chain (profiles, env vars, IAM/instance/container roles,
SSO, or an explicitly configured STS assume-role) and never touches secret
material itself. Clients are cached per (profile, service, region).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import boto3
import botocore.session
from botocore.config import Config as BotoConfig

from ..config import get_config
from ..errors import AwsResult, aws_call

log = logging.getLogger("s3x.aws.session")

_USER_AGENT = "s3x/1.0"


class SessionManager:
    def __init__(self, db=None):
        self._db = db
        self._lock = threading.RLock()
        self._sessions: dict[str, boto3.Session] = {}
        self._clients: dict[tuple, Any] = {}
        self._identity_cache: dict[str, dict] = {}
        self._bucket_region_cache: dict[tuple, str] = {}
        cfg = get_config()
        self._active_profile: str | None = cfg.default_profile
        self._active_region: str = cfg.default_region
        if db is not None:
            saved = db.get_setting("active_profile")
            if saved is not None:
                self._active_profile = saved or None
            saved_region = db.get_setting("active_region")
            if saved_region:
                self._active_region = saved_region

    # ---------------------------------------------------------- profiles ----

    def available_profiles(self) -> list[str]:
        try:
            profiles = list(botocore.session.Session().available_profiles)
        except Exception:  # corrupt config file should not kill the app
            profiles = []
        return sorted(set(profiles))

    @property
    def active_profile(self) -> str | None:
        return self._active_profile

    @property
    def active_region(self) -> str:
        return self._active_region

    def set_active(self, profile: str | None = "<keep>", region: str | None = None) -> None:
        with self._lock:
            if profile != "<keep>":
                self._active_profile = profile or None
                self._identity_cache.pop(self._profile_key(), None)
            if region:
                self._active_region = region
            if self._db is not None:
                self._db.set_setting("active_profile", self._active_profile or "")
                self._db.set_setting("active_region", self._active_region)

    def _profile_key(self, profile: str | None = None) -> str:
        p = self._active_profile if profile is None else profile
        return p or "__default__"

    # ---------------------------------------------------------- sessions ----

    def session(self, profile: str | None = None) -> boto3.Session:
        key = self._profile_key(profile)
        with self._lock:
            if key not in self._sessions:
                name = None if key == "__default__" else key
                self._sessions[key] = boto3.Session(profile_name=name)
            return self._sessions[key]

    def _boto_config(self) -> BotoConfig:
        cfg = get_config()
        return BotoConfig(
            retries={"max_attempts": cfg.max_api_retries, "mode": "adaptive"},
            user_agent_extra=_USER_AGENT,
            connect_timeout=10,
            read_timeout=60,
        )

    def client(self, service: str, region: str | None = None,
               profile: str | None = None) -> Any:
        region = region or self._active_region
        key = (self._profile_key(profile), service, region)
        with self._lock:
            if key not in self._clients:
                self._clients[key] = self.session(profile).client(
                    service, region_name=region, config=self._boto_config())
            return self._clients[key]

    def s3(self, region: str | None = None, profile: str | None = None):
        return self.client("s3", region, profile)

    def s3control(self, region: str | None = None, profile: str | None = None):
        return self.client("s3control", region, profile)

    def sts(self, profile: str | None = None):
        return self.client("sts", None, profile)

    def clear_caches(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._clients.clear()
            self._identity_cache.clear()
            self._bucket_region_cache.clear()

    # ---------------------------------------------------------- identity ----

    def identity(self, profile: str | None = None, refresh: bool = False) -> AwsResult:
        key = self._profile_key(profile)
        with self._lock:
            if not refresh and key in self._identity_cache:
                return AwsResult(ok=True, data=self._identity_cache[key])
        sts = self.sts(profile)
        result = aws_call(lambda: sts.get_caller_identity(), "sts:GetCallerIdentity")
        if result.ok and result.data:
            data = {
                "account_id": result.data.get("Account"),
                "arn": result.data.get("Arn"),
                "user_id": result.data.get("UserId"),
            }
            with self._lock:
                self._identity_cache[key] = data
            return AwsResult(ok=True, data=data)
        return result

    # ---------------------------------------------------- bucket regions ----

    def bucket_region(self, bucket: str, profile: str | None = None) -> str:
        """Resolve a bucket's region (cached); falls back to active region."""
        key = (self._profile_key(profile), bucket)
        with self._lock:
            if key in self._bucket_region_cache:
                return self._bucket_region_cache[key]
        s3 = self.s3(profile=profile)
        result = aws_call(lambda: s3.get_bucket_location(Bucket=bucket),
                          "s3:GetBucketLocation", bucket)
        region = self._active_region
        if result.ok and result.data is not None:
            loc = result.data.get("LocationConstraint")
            region = {"": "us-east-1", None: "us-east-1", "EU": "eu-west-1"}.get(loc, loc or "us-east-1")
        else:
            # HeadBucket returns the region in a header even on 403/301
            try:
                head = s3.head_bucket(Bucket=bucket)
                region = head["ResponseMetadata"]["HTTPHeaders"].get("x-amz-bucket-region", region)
            except Exception as exc:
                headers = getattr(exc, "response", {}) or {}
                region = (headers.get("ResponseMetadata", {}).get("HTTPHeaders", {})
                          .get("x-amz-bucket-region", region))
        with self._lock:
            self._bucket_region_cache[key] = region
        return region

    def s3_for_bucket(self, bucket: str, profile: str | None = None):
        return self.s3(region=self.bucket_region(bucket, profile), profile=profile)


_manager: SessionManager | None = None
_manager_lock = threading.Lock()


def get_session_manager(db=None) -> SessionManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = SessionManager(db=db)
        return _manager


def reset_session_manager() -> None:
    global _manager
    with _manager_lock:
        _manager = None

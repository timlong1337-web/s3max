"""Structured AWS error handling for S3X.

Every AWS wrapper returns an ``AwsResult`` so routes and services never have
to guess whether a failure was a missing permission, a missing resource, an
unsupported capability, throttling, or a real fault.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionError as BotoConnectionError,
    EndpointConnectionError,
    NoCredentialsError,
    ProfileNotFound,
)

log = logging.getLogger("s3x.aws")

# Error-code categories -------------------------------------------------------

PERMISSION_CODES = {
    "AccessDenied", "AccessDeniedException", "UnauthorizedOperation",
    "Forbidden", "AuthorizationError", "NotAuthorized", "403",
}
NOT_FOUND_CODES = {
    "NoSuchBucket", "NoSuchKey", "NoSuchUpload", "404", "NotFound",
    "NoSuchTagSet", "NoSuchLifecycleConfiguration", "NoSuchCORSConfiguration",
    "NoSuchWebsiteConfiguration", "ReplicationConfigurationNotFoundError",
    "NoSuchPublicAccessBlockConfiguration", "ServerSideEncryptionConfigurationNotFoundError",
    "ObjectLockConfigurationNotFoundError", "NoSuchAccessPoint",
    "NoSuchConfiguration", "NoSuchBucketPolicy", "OwnershipControlsNotFoundError",
    "NoSuchOwnershipControls", "NoSuchJob", "NoSuchMultiRegionAccessPoint",
}
# "not configured" codes are not errors at all for inspection endpoints —
# they mean the feature simply is not enabled on the bucket.
UNCONFIGURED_CODES = {
    "NoSuchTagSet", "NoSuchLifecycleConfiguration", "NoSuchCORSConfiguration",
    "NoSuchWebsiteConfiguration", "ReplicationConfigurationNotFoundError",
    "NoSuchPublicAccessBlockConfiguration", "ServerSideEncryptionConfigurationNotFoundError",
    "ObjectLockConfigurationNotFoundError", "NoSuchBucketPolicy",
    "OwnershipControlsNotFoundError", "NoSuchOwnershipControls",
    "NoSuchConfiguration",
}
THROTTLE_CODES = {"SlowDown", "Throttling", "ThrottlingException", "RequestLimitExceeded", "503"}
TOKEN_CODES = {"ExpiredToken", "ExpiredTokenException", "InvalidToken", "InvalidClientTokenId", "RequestExpired"}
STATE_CODES = {"InvalidObjectState", "RestoreAlreadyInProgress", "OperationAborted", "InvalidBucketState"}
UNSUPPORTED_CODES = {"NotImplemented", "MethodNotAllowed", "XNotImplemented", "UnsupportedOperation"}


@dataclass
class AwsError:
    code: str
    message: str
    category: str  # permission | not_found | unconfigured | throttle | token | state | unsupported | network | credentials | other
    http_status: int | None = None
    operation: str | None = None
    resource: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "category": self.category,
            "http_status": self.http_status,
            "operation": self.operation,
            "resource": self.resource,
            "permission_required": self.category == "permission",
            "unsupported": self.category == "unsupported",
        }


@dataclass
class AwsResult:
    ok: bool
    data: Any = None
    error: AwsError | None = None
    # True when a config-inspection call found the feature not configured
    unconfigured: bool = False

    @property
    def denied(self) -> bool:
        return bool(self.error and self.error.category == "permission")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok, "unconfigured": self.unconfigured}
        if self.ok:
            out["data"] = self.data
        if self.error:
            out["error"] = self.error.to_dict()
        return out


def categorize(code: str, status: int | None = None) -> str:
    if code in PERMISSION_CODES or status == 403:
        return "permission"
    if code in UNCONFIGURED_CODES:
        return "unconfigured"
    if code in NOT_FOUND_CODES or status == 404:
        return "not_found"
    if code in THROTTLE_CODES:
        return "throttle"
    if code in TOKEN_CODES:
        return "token"
    if code in STATE_CODES:
        return "state"
    if code in UNSUPPORTED_CODES or status == 501:
        return "unsupported"
    if code.startswith("KMS") or code in {"KMS.NotFoundException", "KMS.DisabledException", "KMSInvalidStateException"}:
        return "kms"
    return "other"


def classify_client_error(exc: ClientError, operation: str = "", resource: str = "") -> AwsError:
    err = exc.response.get("Error", {}) if exc.response else {}
    code = err.get("Code", "Unknown")
    message = err.get("Message", str(exc))
    status = (exc.response or {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
    return AwsError(code=code, message=message, category=categorize(code, status),
                    http_status=status, operation=operation, resource=resource)


def aws_call(fn: Callable[[], Any], operation: str = "", resource: str = "",
             unconfigured_ok: bool = True) -> AwsResult:
    """Run an AWS SDK call and return a structured result.

    Retries are left to botocore's configured retry mode (adaptive); this
    wrapper only classifies terminal outcomes.
    """
    try:
        return AwsResult(ok=True, data=fn())
    except ClientError as exc:
        error = classify_client_error(exc, operation, resource)
        if unconfigured_ok and error.category == "unconfigured":
            return AwsResult(ok=True, data=None, unconfigured=True)
        if error.category not in {"not_found", "unconfigured"}:
            log.warning("AWS %s on %s failed: %s %s", operation, resource, error.code, error.message)
        return AwsResult(ok=False, error=error)
    except (NoCredentialsError,) as exc:
        return AwsResult(ok=False, error=AwsError(
            code="NoCredentials", message=str(exc) or "No AWS credentials found in the provider chain",
            category="credentials", operation=operation, resource=resource))
    except ProfileNotFound as exc:
        return AwsResult(ok=False, error=AwsError(
            code="ProfileNotFound", message=str(exc), category="credentials",
            operation=operation, resource=resource))
    except (EndpointConnectionError, BotoConnectionError) as exc:
        return AwsResult(ok=False, error=AwsError(
            code="NetworkError", message=str(exc), category="network",
            operation=operation, resource=resource))
    except BotoCoreError as exc:
        return AwsResult(ok=False, error=AwsError(
            code=type(exc).__name__, message=str(exc), category="other",
            operation=operation, resource=resource))

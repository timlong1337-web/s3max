"""Shared route utilities."""

from __future__ import annotations

from functools import wraps

from flask import current_app, jsonify, request

from ..errors import AwsResult


def db():
    return current_app.extensions["s3x_db"]


def sm():
    return current_app.extensions["s3x_sm"]


def engine():
    return current_app.extensions["s3x_engine"]


def active_profile() -> str | None:
    return sm().active_profile


def profile_key() -> str:
    return sm().active_profile or "__default__"


def json_error(message: str, status: int = 400, **extra):
    return jsonify({"ok": False, "error": {"message": message, **extra}}), status


def aws_response(result: AwsResult, status_ok: int = 200):
    """Serialize an AwsResult with an HTTP status that mirrors its category."""
    payload = result.to_dict()
    if result.ok:
        return jsonify(payload), status_ok
    err = result.error
    status = {"permission": 403, "not_found": 404, "credentials": 401,
              "throttle": 429, "network": 502, "token": 401}.get(
        err.category if err else "other", 0)
    if not status:
        # mirror AWS's own 4xx (bad request, invalid names, ...) else 502
        status = err.http_status if err and err.http_status and 400 <= err.http_status < 500 else 502
    return jsonify(payload), status


def body() -> dict:
    return request.get_json(silent=True) or {}


def require_fields(data: dict, *fields):
    missing = [f for f in fields if not data.get(f)]
    if missing:
        return json_error(f"Missing required field(s): {', '.join(missing)}", 400)
    return None


def audited(operation: str):
    """Decorator: record the operation in the audit log after it returns."""
    from ..database.models import AuditStore

    def wrap(fn):
        @wraps(fn)
        def inner(*args, **kwargs):
            resp = fn(*args, **kwargs)
            try:
                status = resp[1] if isinstance(resp, tuple) else getattr(resp, "status_code", 200)
                ident = sm().identity()
                account = ident.data.get("account_id") if ident.ok and ident.data else None
                AuditStore(db()).record(
                    operation=operation,
                    resource=request.view_args.get("bucket", "") if request.view_args else "",
                    result="ok" if int(status) < 400 else f"error:{status}",
                    profile=profile_key(), account_id=account,
                    details={"path": request.path, "method": request.method})
            except Exception:  # audit must never break the request
                current_app.logger.exception("audit record failed")
            return resp
        return inner
    return wrap


def paginate_args(default_limit: int = 50, max_limit: int = 500) -> tuple[int, int]:
    try:
        limit = min(int(request.args.get("limit", default_limit)), max_limit)
    except ValueError:
        limit = default_limit
    try:
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        offset = 0
    return limit, offset

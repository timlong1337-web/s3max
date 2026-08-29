"""Account / profile level helpers."""

from __future__ import annotations

from ..errors import AwsResult, aws_call
from .session import SessionManager


def account_summary(sm: SessionManager, profile: str | None = None) -> dict:
    """Identity + region info for the top bar. Never raises."""
    ident = sm.identity(profile)
    out = {
        "profile": (profile if profile is not None else sm.active_profile) or "(default chain)",
        "region": sm.active_region,
        "account_id": None,
        "arn": None,
        "connected": False,
        "error": None,
    }
    if ident.ok and ident.data:
        out.update(account_id=ident.data["account_id"], arn=ident.data["arn"], connected=True)
    elif ident.error:
        out["error"] = ident.error.to_dict()
    return out


def list_regions(sm: SessionManager, profile: str | None = None) -> AwsResult:
    """Regions available for S3 (via EC2 DescribeRegions when permitted, else a
    curated static list from the SDK's endpoint data)."""
    try:
        session = sm.session(profile)
        regions = session.get_available_regions("s3")
        if regions:
            return AwsResult(ok=True, data=sorted(regions))
    except Exception:
        pass
    ec2 = sm.client("ec2", profile=profile)
    result = aws_call(lambda: ec2.describe_regions(), "ec2:DescribeRegions")
    if result.ok and result.data:
        return AwsResult(ok=True, data=sorted(r["RegionName"] for r in result.data.get("Regions", [])))
    return result


def profile_overview(sm: SessionManager) -> list[dict]:
    """All configured profiles with a lightweight, lazily-verified status."""
    out = []
    for name in sm.available_profiles():
        out.append({"name": name, "active": name == sm.active_profile})
    if not out:
        out.append({"name": "(default chain)", "active": sm.active_profile is None})
    return out

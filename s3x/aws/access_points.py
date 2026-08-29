"""S3 Access Points and Multi-Region Access Points (s3control API)."""

from __future__ import annotations

import json

from ..errors import AwsResult, aws_call
from .session import SessionManager


def list_access_points(sm: SessionManager, account_id: str, bucket: str | None = None,
                       region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)

    def _list():
        out = []
        kwargs = {"AccountId": account_id}
        if bucket:
            kwargs["Bucket"] = bucket
        paginator = ctl.get_paginator("list_access_points")
        for page in paginator.paginate(**kwargs):
            for ap in page.get("AccessPointList", []):
                out.append({
                    "name": ap.get("Name"),
                    "bucket": ap.get("Bucket"),
                    "network_origin": ap.get("NetworkOrigin"),
                    "vpc_id": (ap.get("VpcConfiguration") or {}).get("VpcId"),
                    "arn": ap.get("AccessPointArn"),
                    "alias": ap.get("Alias"),
                    "bucket_account": ap.get("BucketAccountId"),
                })
        return out

    return aws_call(_list, "s3:ListAccessPoints", account_id)


def get_access_point(sm: SessionManager, account_id: str, name: str,
                     region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)
    return aws_call(lambda: ctl.get_access_point(AccountId=account_id, Name=name),
                    "s3:GetAccessPoint", name)


def get_access_point_policy(sm: SessionManager, account_id: str, name: str,
                            region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)
    res = aws_call(lambda: ctl.get_access_point_policy(AccountId=account_id, Name=name),
                   "s3:GetAccessPointPolicy", name)
    if res.ok and res.data:
        try:
            res.data = json.loads(res.data.get("Policy", "{}"))
        except json.JSONDecodeError:
            res.data = {"_raw": res.data.get("Policy")}
    return res


def list_multi_region_access_points(sm: SessionManager, account_id: str,
                                    profile: str | None = None) -> AwsResult:
    # MRAP control-plane lives in us-west-2
    ctl = sm.s3control(region="us-west-2", profile=profile)

    def _list():
        out = []
        paginator = ctl.get_paginator("list_multi_region_access_points")
        for page in paginator.paginate(AccountId=account_id):
            for ap in page.get("AccessPoints", []):
                out.append({
                    "name": ap.get("Name"),
                    "alias": ap.get("Alias"),
                    "status": ap.get("Status"),
                    "created": ap["CreatedAt"].isoformat() if ap.get("CreatedAt") else None,
                    "regions": [{"bucket": r.get("Bucket"), "region": r.get("Region")}
                                for r in ap.get("Regions", [])],
                })
        return out

    return aws_call(_list, "s3:ListMultiRegionAccessPoints", account_id)

"""S3 Batch Operations (s3control jobs)."""

from __future__ import annotations

from typing import Any

from ..errors import AwsResult, aws_call
from .session import SessionManager


def list_jobs(sm: SessionManager, account_id: str, region: str | None = None,
              statuses: list[str] | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)

    def _list():
        out = []
        kwargs: dict[str, Any] = {"AccountId": account_id}
        if statuses:
            kwargs["JobStatuses"] = statuses
        paginator = ctl.get_paginator("list_jobs")
        for page in paginator.paginate(**kwargs):
            for j in page.get("Jobs", []):
                pr = j.get("ProgressSummary", {}) or {}
                out.append({
                    "job_id": j.get("JobId"),
                    "description": j.get("Description"),
                    "operation": j.get("Operation"),
                    "status": j.get("Status"),
                    "priority": j.get("Priority"),
                    "created": j["CreationTime"].isoformat() if j.get("CreationTime") else None,
                    "terminated": j["TerminationDate"].isoformat() if j.get("TerminationDate") else None,
                    "total_tasks": pr.get("TotalNumberOfTasks"),
                    "succeeded": pr.get("NumberOfTasksSucceeded"),
                    "failed": pr.get("NumberOfTasksFailed"),
                })
        return out

    return aws_call(_list, "s3:ListJobs(batch)", account_id)


def describe_job(sm: SessionManager, account_id: str, job_id: str,
                 region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)
    return aws_call(lambda: ctl.describe_job(AccountId=account_id, JobId=job_id),
                    "s3:DescribeJob(batch)", job_id)


def create_job(sm: SessionManager, account_id: str, *, operation: dict,
               manifest: dict, report: dict, role_arn: str, priority: int = 10,
               description: str = "", confirmation_required: bool = True,
               region: str | None = None, profile: str | None = None) -> AwsResult:
    """Create an S3 Batch Operations job. The caller builds operation/manifest/report
    dicts in boto3's native shapes (see services.batch_builder)."""
    ctl = sm.s3control(region=region, profile=profile)
    return aws_call(
        lambda: ctl.create_job(
            AccountId=account_id, ConfirmationRequired=confirmation_required,
            Operation=operation, Report=report, Manifest=manifest,
            Priority=priority, RoleArn=role_arn, Description=description[:256]),
        "s3:CreateJob(batch)", account_id)


def update_job_status(sm: SessionManager, account_id: str, job_id: str,
                      requested_status: str, reason: str = "",
                      region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)
    kwargs: dict[str, Any] = {"AccountId": account_id, "JobId": job_id,
                              "RequestedJobStatus": requested_status}
    if reason:
        kwargs["StatusUpdateReason"] = reason[:256]
    return aws_call(lambda: ctl.update_job_status(**kwargs), "s3:UpdateJobStatus(batch)", job_id)


def update_job_priority(sm: SessionManager, account_id: str, job_id: str, priority: int,
                        region: str | None = None, profile: str | None = None) -> AwsResult:
    ctl = sm.s3control(region=region, profile=profile)
    return aws_call(
        lambda: ctl.update_job_priority(AccountId=account_id, JobId=job_id, Priority=priority),
        "s3:UpdateJobPriority(batch)", job_id)

"""Security Center: full-account S3 security audit.

Combines bucket configuration state (Block Public Access, encryption,
versioning, logging, Object Lock, lifecycle, website hosting, ACLs,
ownership) with deep bucket-policy analysis. Every finding carries severity,
confidence, evidence, and remediation. Public-accessibility claims are only
CONFIRMED when policy-status/ACL evidence actually supports them.
"""

from __future__ import annotations

import logging

from ..aws import buckets as aws_buckets
from ..aws import policies as aws_policies
from ..aws.session import SessionManager
from ..config import get_config
from ..database.database import Database
from ..database.models import FindingStore
from . import policy_analysis
from .discovery import list_cached_buckets

log = logging.getLogger("s3x.security")

ALL_USERS_URI = "http://acs.amazonaws.com/groups/global/AllUsers"
AUTH_USERS_URI = "http://acs.amazonaws.com/groups/global/AuthenticatedUsers"


def scan_account(sm: SessionManager, db: Database, profile: str | None,
                 buckets: list[dict] | None = None, ctx=None) -> dict:
    """Run a full security scan; findings are persisted under a new scan id."""
    store = FindingStore(db)
    profile_key = profile or sm.active_profile or "__default__"
    if buckets is None:
        buckets = list_cached_buckets(db, profile_key)
    scan_id = store.create_scan(profile_key, f"{len(buckets)} buckets")
    ident = sm.identity(profile)
    owner_account = ident.data.get("account_id") if ident.ok and ident.data else None

    all_findings: list[dict] = []
    for i, bucket in enumerate(buckets):
        if ctx:
            ctx.checkpoint()
            ctx.progress(fraction=i / max(len(buckets), 1),
                         text=f"Auditing {bucket['name']}", done_items=i,
                         total_items=len(buckets))
        try:
            all_findings += audit_bucket(sm, bucket, profile, owner_account)
        except Exception as exc:  # per-bucket isolation
            log.warning("Audit failed for %s: %s", bucket["name"], exc)
            all_findings.append({
                "rule_id": "SEC-ERR", "severity": "INFO", "confidence": "UNKNOWN",
                "resource": bucket["name"], "resource_type": "bucket",
                "title": "Audit incomplete for this bucket",
                "description": f"Security checks could not complete: {exc}",
                "evidence": {}, "remediation": "Verify permissions and retry the scan."})

    if all_findings:
        store.add_findings(scan_id, profile_key, all_findings)
    score = compute_score(all_findings)
    store.finish_scan(scan_id, len(buckets), score)
    counts = _severity_counts(all_findings)
    return {"scan_id": scan_id, "score": score, "counts": counts,
            "buckets_scanned": len(buckets), "findings": len(all_findings)}


def _severity_counts(findings: list[dict]) -> dict:
    out = {s: 0 for s in policy_analysis.SEVERITIES}
    for f in findings:
        out[f["severity"]] = out.get(f["severity"], 0) + 1
    return out


def compute_score(findings: list[dict]) -> int:
    cfg = get_config()
    weights = {"CRITICAL": cfg.security_score_critical_weight,
               "HIGH": cfg.security_score_high_weight,
               "MEDIUM": cfg.security_score_medium_weight,
               "LOW": cfg.security_score_low_weight, "INFO": 0}
    penalty = sum(weights.get(f["severity"], 0) for f in findings)
    return max(0, 100 - penalty)


def audit_bucket(sm: SessionManager, bucket: dict, profile: str | None,
                 owner_account: str | None) -> list[dict]:
    """All checks for one bucket. `bucket` is an enriched cache row."""
    name = bucket["name"]
    findings: list[dict] = []
    errors = bucket.get("errors") or {}

    def add(rule_id, severity, confidence, title, description, evidence=None, remediation=""):
        findings.append({
            "rule_id": rule_id, "severity": severity, "confidence": confidence,
            "resource": name, "resource_type": "bucket", "title": title,
            "description": description, "evidence": evidence or {},
            "remediation": remediation})

    # --- Block Public Access ------------------------------------------------
    bpa = bucket.get("bpa")
    if bpa is None and "bpa" not in errors:
        add("SEC-BPA-1", "HIGH", "CONFIRMED", "Block Public Access not configured",
            "The bucket has no PublicAccessBlock configuration; account-level settings (if any) "
            "are the only guardrail against public ACLs and policies.",
            {"public_access_block": None},
            "Enable all four Block Public Access settings on the bucket.")
    elif bpa and not all(bpa.values()):
        disabled = [k for k, v in bpa.items() if not v]
        add("SEC-BPA-2", "HIGH", "CONFIRMED",
            "Block Public Access partially disabled",
            f"These protections are off: {', '.join(disabled)}.",
            {"public_access_block": bpa},
            "Enable all four Block Public Access settings unless public access is an explicit "
            "business requirement.")
    elif "bpa" in errors:
        add("SEC-BPA-3", "INFO", "UNKNOWN", "Block Public Access state unknown",
            "s3:GetPublicAccessBlock was denied; public-access posture cannot be fully assessed.",
            {"error": errors["bpa"]}, "Grant s3:GetBucketPublicAccessBlock to the audit principal.")

    # --- Public policy status ----------------------------------------------
    if bucket.get("public_access") == "Public":
        add("SEC-PUB-1", "CRITICAL", "CONFIRMED", "Bucket policy is public",
            "AWS policy-status evaluation (s3:GetBucketPolicyStatus) reports this bucket's policy "
            "as public.",
            {"policy_status": "IsPublic=true"},
            "Rewrite the bucket policy to remove public grants, then enable Block Public Access.")

    # --- ACLs ---------------------------------------------------------------
    acl_res = aws_buckets.get_acl(sm, name, profile)
    if acl_res.ok and acl_res.data:
        grants = acl_res.data.get("Grants", []) or []
        public_grants = [g for g in grants
                         if (g.get("Grantee", {}) or {}).get("URI") == ALL_USERS_URI]
        auth_grants = [g for g in grants
                       if (g.get("Grantee", {}) or {}).get("URI") == AUTH_USERS_URI]
        bpa_ignores_acls = bool(bpa and bpa.get("ignore_public_acls"))
        if public_grants:
            perms = sorted({g.get("Permission") for g in public_grants})
            add("SEC-ACL-1",
                "MEDIUM" if bpa_ignores_acls else "CRITICAL",
                "LIKELY" if bpa_ignores_acls else "CONFIRMED",
                "ACL grants access to AllUsers" + (" (neutralized by BPA)" if bpa_ignores_acls else ""),
                f"The bucket ACL grants {', '.join(perms)} to everyone."
                + (" IgnorePublicAcls is on, so the grant is currently ineffective, but the ACL "
                   "itself remains misconfigured." if bpa_ignores_acls else ""),
                {"grants": perms}, "Remove the AllUsers ACL grants; prefer bucket policies.")
        if auth_grants:
            perms = sorted({g.get("Permission") for g in auth_grants})
            add("SEC-ACL-2", "MEDIUM" if bpa_ignores_acls else "HIGH",
                "LIKELY" if bpa_ignores_acls else "CONFIRMED",
                "ACL grants access to any authenticated AWS user",
                f"The bucket ACL grants {', '.join(perms)} to AuthenticatedUsers — effectively any "
                "AWS account in the world.",
                {"grants": perms}, "Remove AuthenticatedUsers grants.")
    elif acl_res.error and acl_res.error.category == "permission":
        add("SEC-ACL-3", "INFO", "UNKNOWN", "ACL not readable",
            "s3:GetBucketAcl was denied; ACL exposure cannot be assessed.",
            {"error": "permission"}, "Grant s3:GetBucketAcl to the audit principal.")

    # --- Object Ownership ---------------------------------------------------
    own = aws_buckets.get_ownership_controls(sm, name, profile)
    if own.ok and own.data and own.data.get("object_ownership") not in ("BucketOwnerEnforced", None):
        add("SEC-OWN-1", "LOW", "CONFIRMED",
            f"Object Ownership is {own.data['object_ownership']} (ACLs enabled)",
            "ACLs are still honored on this bucket. BucketOwnerEnforced disables object ACLs and "
            "simplifies access management.",
            {"object_ownership": own.data["object_ownership"]},
            "Set Object Ownership to BucketOwnerEnforced.")
    elif own.ok and (own.unconfigured or (own.data and own.data.get("object_ownership") is None)):
        add("SEC-OWN-2", "LOW", "LIKELY", "Object Ownership not configured",
            "No ownership controls set; legacy ACL behavior applies.",
            {}, "Set Object Ownership to BucketOwnerEnforced.")

    # --- Policy analysis ----------------------------------------------------
    pol = aws_policies.get_bucket_policy(sm, name, profile)
    if pol.ok and pol.data:
        analysis = policy_analysis.analyze_policy(pol.data, owner_account=owner_account,
                                                  resource_name=name)
        for f in analysis["findings"]:
            f = dict(f)
            f["resource"] = name
            f["resource_type"] = "bucket"
            findings.append(f)
    elif pol.ok and pol.unconfigured:
        add("SEC-TLS-1", "LOW", "CONFIRMED", "No TLS-enforcement policy",
            "The bucket has no policy, so nothing denies insecure (non-TLS) transport.",
            {}, 'Add a bucket policy denying requests with "aws:SecureTransport": "false".')
    elif pol.error and pol.error.category == "permission":
        add("SEC-POL-0", "INFO", "UNKNOWN", "Bucket policy not readable",
            "s3:GetBucketPolicy was denied; policy exposure cannot be assessed.",
            {"error": "permission"}, "Grant s3:GetBucketPolicy to the audit principal.")

    # --- Encryption ---------------------------------------------------------
    enc = bucket.get("encryption_type")
    if enc in (None, "None"):
        add("SEC-ENC-1", "MEDIUM", "CONFIRMED", "No default encryption configured",
            "New objects rely on S3's implicit SSE-S3 default; no bucket-level policy enforces "
            "KMS or customer-managed keys.",
            {"encryption": enc}, "Configure default encryption (SSE-KMS with a CMK for sensitive data).")
    elif enc == "AES256":
        add("SEC-ENC-2", "INFO", "CONFIRMED", "Default encryption is SSE-S3 (AES256)",
            "SSE-S3 protects data at rest but offers no key-usage audit trail or cross-account "
            "control. Consider SSE-KMS for sensitive data.",
            {"encryption": enc}, "Evaluate SSE-KMS with a customer-managed key.")

    # --- Versioning / logging / lock / lifecycle / replication / website ---
    if bucket.get("versioning") != "Enabled":
        add("SEC-VER-1", "MEDIUM", "CONFIRMED", "Versioning disabled",
            "Deleted or overwritten objects cannot be recovered.",
            {"versioning": bucket.get("versioning")}, "Enable bucket versioning.")
    if not bucket.get("logging_enabled"):
        add("SEC-LOG-1", "MEDIUM", "CONFIRMED", "Server access logging disabled",
            "No S3 access logs are captured for this bucket (CloudTrail data events may still "
            "cover it — not assessed here).",
            {}, "Enable server access logging or CloudTrail S3 data events.")
    if bucket.get("object_lock") != "Enabled":
        add("SEC-LCK-1", "INFO", "CONFIRMED", "Object Lock not enabled",
            "WORM protection is unavailable; consider it for compliance-critical data. "
            "(Object Lock can only be enabled via versioned buckets and, for existing buckets, "
            "AWS Support.)", {}, "Evaluate Object Lock for immutable retention requirements.")
    if (bucket.get("lifecycle_rules") or 0) == 0:
        add("SEC-LCM-1", "LOW", "CONFIRMED", "No lifecycle rules",
            "Old versions and incomplete multipart uploads are never cleaned up automatically, "
            "raising cost and data-sprawl risk.",
            {}, "Add lifecycle rules (abort incomplete uploads, expire noncurrent versions).")
    if bucket.get("website_enabled"):
        add("SEC-WEB-1", "HIGH", "CONFIRMED", "Static website hosting enabled",
            "Website hosting serves objects over HTTP without authentication when combined with "
            "public read access.",
            {}, "Disable website hosting unless intentional; prefer CloudFront + OAC.")
    if bucket.get("versioning") == "Enabled" and not bucket.get("replication"):
        add("SEC-REP-1", "INFO", "CONFIRMED", "No replication configured",
            "Bucket data exists in a single region only.",
            {}, "Consider Cross-Region Replication for resilience-critical data.")

    return findings

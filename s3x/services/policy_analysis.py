"""IAM-style policy parsing and analysis (bucket, access point, and KMS policies).

Pure Python, no AWS calls: takes a policy document dict and produces a
normalized model plus findings. Used by the Security Center, the Policy
Analyzer page, and the "why can this principal access this?" explainer.

This analyzer reasons only over the statements it is given — it does not
attempt to resolve IAM identity policies, SCPs, permission boundaries, or
session policies, and it says so in its confidence levels.
"""

from __future__ import annotations

import fnmatch
import re
from typing import Any

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")
CONFIDENCE = ("CONFIRMED", "LIKELY", "POTENTIAL", "UNKNOWN")

WRITE_ACTIONS = {"s3:putobject", "s3:deleteobject", "s3:deleteobjectversion",
                 "s3:putbucketpolicy", "s3:putbucketacl", "s3:putobjectacl",
                 "s3:deletebucket", "s3:putlifecycleconfiguration",
                 "s3:putencryptionconfiguration", "s3:putreplicationconfiguration",
                 "s3:putbucketversioning", "s3:bypassgovernanceretention"}
READ_ACTIONS = {"s3:getobject", "s3:getobjectversion", "s3:listbucket",
                "s3:listbucketversions", "s3:getbucketpolicy"}


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def normalize_policy(policy: dict) -> list[dict]:
    """Flatten a policy document into normalized statement dicts."""
    statements = []
    for i, stmt in enumerate(_as_list(policy.get("Statement"))):
        if not isinstance(stmt, dict):
            continue
        principal = stmt.get("Principal")
        not_principal = stmt.get("NotPrincipal")
        principals, principal_kind = _normalize_principal(principal)
        statements.append({
            "index": i,
            "sid": stmt.get("Sid") or f"Statement{i + 1}",
            "effect": stmt.get("Effect", "Deny"),
            "principals": principals,
            "principal_kind": principal_kind,   # '*', 'aws', 'service', 'federated', 'canonical', 'none'
            "has_not_principal": not_principal is not None,
            "actions": [a.lower() for a in _as_list(stmt.get("Action"))],
            "not_actions": [a.lower() for a in _as_list(stmt.get("NotAction"))],
            "resources": _as_list(stmt.get("Resource")),
            "not_resources": _as_list(stmt.get("NotResource")),
            "conditions": stmt.get("Condition") or {},
        })
    return statements


def _normalize_principal(principal: Any) -> tuple[list[str], str]:
    if principal is None:
        return [], "none"
    if principal == "*":
        return ["*"], "*"
    if isinstance(principal, dict):
        out, kind = [], "aws"
        for k, v in principal.items():
            vals = _as_list(v)
            out += [str(x) for x in vals]
            if k.lower() == "service":
                kind = "service"
            elif k.lower() == "federated":
                kind = "federated"
            elif k.lower() == "canonicaluser":
                kind = "canonical"
            if "*" in vals:
                kind = "*"
        return out, kind
    return [str(principal)], "aws"


def principal_account(arn: str) -> str | None:
    m = re.match(r"arn:aws[a-z-]*:(?:iam|sts)::(\d{12}):", arn)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{12}", arn):
        return arn
    return None


# ------------------------------------------------------------ conditions ----

def condition_summary(conditions: dict) -> dict:
    """Classify conditions relevant to security posture."""
    flat = {}
    for op, kv in (conditions or {}).items():
        for key, val in (kv or {}).items():
            flat[(op.lower(), key.lower())] = val
    out = {
        "has_conditions": bool(flat),
        "requires_tls": False, "denies_insecure_transport": False,
        "source_ip": [], "vpc": [], "vpce": [],
        "source_account": [], "source_arn": [],
        "requires_encryption": False, "requires_kms": False,
        "principal_org": [], "mfa_required": False,
        "restrictive": False,
    }
    for (op, key), val in flat.items():
        vals = [str(v) for v in _as_list(val)]
        if key == "aws:securetransport":
            truthy = vals and vals[0].lower() == "true"
            if op.startswith("bool") and truthy:
                out["requires_tls"] = True
            if op.startswith("bool") and not truthy:
                out["denies_insecure_transport"] = True
        elif key == "aws:sourceip":
            out["source_ip"] += vals
        elif key in ("aws:sourcevpc", "aws:sourcevpce"):
            (out["vpc"] if key == "aws:sourcevpc" else out["vpce"]).extend(vals)
        elif key in ("aws:sourceaccount", "s3:resourceaccount"):
            out["source_account"] += vals
        elif key == "aws:sourcearn":
            out["source_arn"] += vals
        elif key == "s3:x-amz-server-side-encryption":
            out["requires_encryption"] = True
            if any("kms" in v.lower() for v in vals):
                out["requires_kms"] = True
        elif key == "s3:x-amz-server-side-encryption-aws-kms-key-id":
            out["requires_kms"] = True
        elif key == "aws:principalorgid":
            out["principal_org"] += vals
        elif key == "aws:multifactorauthpresent":
            out["mfa_required"] = vals and vals[0].lower() == "true"
    out["restrictive"] = bool(out["source_ip"] or out["vpc"] or out["vpce"] or
                              out["source_account"] or out["source_arn"] or
                              out["principal_org"] or out["mfa_required"])
    return out


# ------------------------------------------------------------- analysis -----

def analyze_policy(policy: dict, *, owner_account: str | None = None,
                   resource_name: str = "") -> dict:
    """Full analysis: normalized statements + findings + flow graph."""
    statements = normalize_policy(policy)
    findings: list[dict] = []

    for stmt in statements:
        cond = condition_summary(stmt["conditions"])
        stmt["condition_summary"] = cond
        is_allow = stmt["effect"] == "Allow"
        wildcard_principal = stmt["principal_kind"] == "*"
        wildcard_action = any(a in ("*", "s3:*") for a in stmt["actions"])
        wildcard_resource = any(r == "*" for r in stmt["resources"])
        anon = wildcard_principal and is_allow

        loc = {"sid": stmt["sid"], "resource": resource_name}

        if anon and not cond["restrictive"]:
            has_write = wildcard_action or any(
                _action_matches(a, w) for a in stmt["actions"] for w in WRITE_ACTIONS)
            findings.append(_finding(
                "POL-001", "CRITICAL" if has_write else "HIGH", "CONFIRMED",
                "Anonymous principal allowed" + (" with write access" if has_write else ""),
                f"Statement '{stmt['sid']}' allows Principal '*' with no restrictive conditions. "
                "Anyone on the internet who can reach this resource may be granted these actions "
                "(subject to Block Public Access settings).",
                {"statement": stmt["sid"], "actions": stmt["actions"][:20]},
                "Replace the wildcard principal with specific AWS principals, or add restrictive "
                "conditions (aws:SourceVpce, aws:SourceIp, aws:PrincipalOrgID).", **loc))
        elif anon and cond["restrictive"]:
            findings.append(_finding(
                "POL-002", "MEDIUM", "LIKELY",
                "Wildcard principal restricted only by conditions",
                f"Statement '{stmt['sid']}' allows Principal '*' but is limited by conditions "
                f"(source IP/VPC/account/org). Effective exposure depends on those values.",
                {"statement": stmt["sid"], "conditions": stmt["conditions"]},
                "Prefer explicit principals over conditioned wildcard principals.", **loc))

        if is_allow and wildcard_action and not wildcard_principal:
            findings.append(_finding(
                "POL-003", "MEDIUM", "CONFIRMED",
                "Wildcard action grant (s3:* or *)",
                f"Statement '{stmt['sid']}' grants all S3 actions to its principals, including "
                "destructive and policy-modifying actions.",
                {"statement": stmt["sid"], "principals": stmt["principals"][:10]},
                "Scope the action list to the operations actually required.", **loc))

        if is_allow and wildcard_resource:
            findings.append(_finding(
                "POL-004", "MEDIUM", "CONFIRMED",
                "Wildcard resource in allow statement",
                f"Statement '{stmt['sid']}' applies to Resource '*'.",
                {"statement": stmt["sid"]},
                "Restrict resources to the specific bucket and object ARNs.", **loc))

        if stmt["has_not_principal"] and is_allow:
            findings.append(_finding(
                "POL-005", "HIGH", "LIKELY",
                "Allow with NotPrincipal",
                f"Statement '{stmt['sid']}' uses NotPrincipal with Allow — this grants access to "
                "every principal except those listed, which is almost never intended.",
                {"statement": stmt["sid"]},
                "Use explicit Principal lists with Allow.", **loc))

        # cross-account principals
        if is_allow and owner_account:
            externals = sorted({acct for p in stmt["principals"]
                                if (acct := principal_account(p)) and acct != owner_account})
            if externals:
                findings.append(_finding(
                    "POL-006", "MEDIUM", "CONFIRMED",
                    f"Cross-account access granted to {len(externals)} external account(s)",
                    f"Statement '{stmt['sid']}' grants access to account(s) "
                    f"{', '.join(externals[:5])}{'…' if len(externals) > 5 else ''}. Verify these "
                    "accounts are trusted.",
                    {"statement": stmt["sid"], "accounts": externals},
                    "Review external accounts; add conditions (aws:PrincipalOrgID) where possible.",
                    **loc))

    # policy-level checks
    if statements and not any(s["condition_summary"]["denies_insecure_transport"]
                              or (s["effect"] == "Deny" and
                                  s["condition_summary"].get("requires_tls") is False and
                                  _has_insecure_transport_deny(s))
                              for s in statements):
        if not any(_has_insecure_transport_deny(s) for s in statements):
            findings.append(_finding(
                "POL-007", "LOW", "CONFIRMED",
                "No deny for insecure (non-TLS) transport",
                "The policy has no statement denying requests where aws:SecureTransport is false; "
                "plain-HTTP access is not explicitly blocked at the policy layer.",
                {}, 'Add a Deny statement with condition {"Bool": {"aws:SecureTransport": "false"}}.',
                sid=None, resource=resource_name))

    return {
        "statements": statements,
        "findings": findings,
        "graph": build_flow_graph(statements),
        "stats": {
            "statements": len(statements),
            "allow": sum(1 for s in statements if s["effect"] == "Allow"),
            "deny": sum(1 for s in statements if s["effect"] == "Deny"),
            "wildcard_principals": sum(1 for s in statements if s["principal_kind"] == "*"),
        },
    }


def _has_insecure_transport_deny(stmt: dict) -> bool:
    if stmt["effect"] != "Deny":
        return False
    for op, kv in (stmt["conditions"] or {}).items():
        for key, val in (kv or {}).items():
            if key.lower() == "aws:securetransport":
                vals = [str(v).lower() for v in _as_list(val)]
                if op.lower().startswith("bool") and "false" in vals:
                    return True
    return False


def _finding(rule_id: str, severity: str, confidence: str, title: str,
             description: str, evidence: dict, remediation: str,
             sid: str | None = None, resource: str = "") -> dict:
    return {
        "rule_id": rule_id, "severity": severity, "confidence": confidence,
        "title": title, "description": description,
        "evidence": {**evidence, **({"sid": sid} if sid else {})},
        "remediation": remediation, "resource": resource or "(policy)",
        "resource_type": "policy",
    }


def build_flow_graph(statements: list[dict]) -> list[dict]:
    """Principal → Condition → Action → Resource → Effect chains for the visualizer."""
    graph = []
    for s in statements:
        graph.append({
            "sid": s["sid"],
            "effect": s["effect"],
            "principals": s["principals"] or (["(resource policy: any attached principal)"]
                                              if s["principal_kind"] == "none" else []),
            "conditions": [f"{op}: {k}" for op, kv in (s["conditions"] or {}).items()
                           for k in (kv or {})] or ["(no conditions)"],
            "actions": (s["actions"] or [f"NOT {a}" for a in s["not_actions"]])[:25],
            "resources": (s["resources"] or [f"NOT {r}" for r in s["not_resources"]])[:10],
        })
    return graph


# ------------------------------------------------- access explanation -------

def _action_matches(pattern: str, action: str) -> bool:
    return fnmatch.fnmatchcase(action.lower(), pattern.lower())


def _resource_matches(pattern: str, resource: str) -> bool:
    if pattern == "*":
        return True
    return fnmatch.fnmatchcase(resource, pattern.replace("?", "[?]"))


def explain_access(policy: dict, principal: str, action: str, resource: str,
                   owner_account: str | None = None) -> dict:
    """'Why can this principal (not) access this resource?' — evaluate the
    given resource policy only. IAM/SCP layers are explicitly out of scope."""
    statements = normalize_policy(policy)
    action = action.lower()
    matches, denies = [], []
    p_acct = principal_account(principal)
    for s in statements:
        principal_hit = (
            s["principal_kind"] == "*" or
            principal in s["principals"] or
            (p_acct and any(principal_account(x) == p_acct for x in s["principals"])) or
            (p_acct and p_acct in s["principals"])
        )
        if s["has_not_principal"]:
            principal_hit = principal not in s["principals"]
        action_hit = (any(_action_matches(a, action) for a in s["actions"]) or
                      (s["not_actions"] and not any(_action_matches(a, action)
                                                    for a in s["not_actions"])))
        resource_hit = (any(_resource_matches(r, resource) for r in s["resources"]) or
                        (s["not_resources"] and not any(_resource_matches(r, resource)
                                                        for r in s["not_resources"])))
        if principal_hit and action_hit and resource_hit:
            entry = {"sid": s["sid"], "effect": s["effect"],
                     "conditions": s["conditions"],
                     "conditional": bool(s["conditions"])}
            (denies if s["effect"] == "Deny" else matches).append(entry)

    if denies:
        verdict, reason = "DENIED", "An explicit Deny statement matches this request."
    elif matches:
        conditional = all(m["conditional"] for m in matches)
        verdict = "ALLOWED_IF_CONDITIONS" if conditional else "ALLOWED"
        reason = ("Allowed by this resource policy" +
                  (" only when its conditions are satisfied." if conditional else "."))
    else:
        verdict = "NOT_ALLOWED_HERE"
        reason = ("No statement in this resource policy matches. Access may still be granted by "
                  "IAM identity policies in the principal's account (same-account) — this tool "
                  "does not evaluate those.")
    return {"verdict": verdict, "reason": reason, "matching_allows": matches,
            "matching_denies": denies,
            "caveat": "Evaluation covers this resource policy only; IAM policies, SCPs, "
                      "permission boundaries and session policies are not evaluated."}

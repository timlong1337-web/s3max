"""Lifecycle configuration analysis, recommendations, and simulation."""

from __future__ import annotations

from typing import Any

CLASS_ORDER = ["STANDARD", "STANDARD_IA", "ONEZONE_IA", "INTELLIGENT_TIERING",
               "GLACIER_IR", "GLACIER", "DEEP_ARCHIVE"]


def analyze_rules(rules: list[dict], bucket: str = "") -> dict:
    """Parse boto3 lifecycle rules into a normalized model + issues."""
    parsed = []
    issues = []
    has_abort_mpu = False
    has_noncurrent_expiration = False
    prefixes_seen: dict[str, list[str]] = {}

    for i, rule in enumerate(rules or []):
        rid = rule.get("ID") or f"rule-{i + 1}"
        flt = rule.get("Filter") or {}
        prefix = flt.get("Prefix", rule.get("Prefix", ""))
        if "And" in flt:
            prefix = flt["And"].get("Prefix", "")
        transitions = [{"days": t.get("Days"), "date": str(t.get("Date") or "") or None,
                        "storage_class": t.get("StorageClass")}
                       for t in rule.get("Transitions", [])]
        nc_transitions = [{"days": t.get("NoncurrentDays"),
                           "storage_class": t.get("StorageClass"),
                           "newer_versions": t.get("NewerNoncurrentVersions")}
                          for t in rule.get("NoncurrentVersionTransitions", [])]
        exp = rule.get("Expiration") or {}
        nc_exp = rule.get("NoncurrentVersionExpiration") or {}
        abort = rule.get("AbortIncompleteMultipartUpload") or {}
        enabled = rule.get("Status") == "Enabled"
        if abort:
            has_abort_mpu = has_abort_mpu or enabled
        if nc_exp:
            has_noncurrent_expiration = has_noncurrent_expiration or enabled
        parsed.append({
            "id": rid, "enabled": enabled, "prefix": prefix,
            "filter_tags": _filter_tags(flt),
            "transitions": transitions,
            "noncurrent_transitions": nc_transitions,
            "expiration_days": exp.get("Days"),
            "expiration_date": str(exp.get("Date") or "") or None,
            "expired_object_delete_marker": exp.get("ExpiredObjectDeleteMarker"),
            "noncurrent_expiration_days": nc_exp.get("NoncurrentDays"),
            "abort_mpu_days": abort.get("DaysAfterInitiation"),
            "object_size_gt": (flt.get("And") or {}).get("ObjectSizeGreaterThan",
                                                         flt.get("ObjectSizeGreaterThan")),
            "object_size_lt": (flt.get("And") or {}).get("ObjectSizeLessThan",
                                                         flt.get("ObjectSizeLessThan")),
        })
        prefixes_seen.setdefault(prefix, []).append(rid)

        if not enabled:
            issues.append({"severity": "LOW", "rule": rid,
                           "title": "Rule disabled",
                           "detail": f"Rule '{rid}' exists but Status is Disabled."})
        # transition ordering sanity
        seq = [t["storage_class"] for t in transitions if t["storage_class"] in CLASS_ORDER]
        if seq != sorted(seq, key=CLASS_ORDER.index):
            issues.append({"severity": "MEDIUM", "rule": rid,
                           "title": "Transitions out of tier order",
                           "detail": f"Rule '{rid}' transitions do not move monotonically colder: {seq}"})
        # IA minimum-size / minimum-days notes
        for t in transitions:
            if t["storage_class"] in ("STANDARD_IA", "ONEZONE_IA") and (t["days"] or 0) < 30:
                issues.append({"severity": "LOW", "rule": rid,
                               "title": "IA transition before 30 days",
                               "detail": "IA classes bill a 30-day minimum; transitioning earlier "
                                         "than day 30 adds cost without benefit."})

    for prefix, ids in prefixes_seen.items():
        if len(ids) > 1:
            issues.append({"severity": "MEDIUM", "rule": ", ".join(ids),
                           "title": "Overlapping rules on the same prefix",
                           "detail": f"Prefix '{prefix or '(all objects)'}' is matched by "
                                     f"{len(ids)} rules; verify precedence is intended."})
    if rules and not has_abort_mpu:
        issues.append({"severity": "MEDIUM", "rule": "-",
                       "title": "No incomplete-multipart-upload cleanup",
                       "detail": "No enabled rule aborts incomplete multipart uploads; abandoned "
                                 "parts accrue storage cost invisibly."})
    if rules and not has_noncurrent_expiration:
        issues.append({"severity": "LOW", "rule": "-",
                       "title": "Noncurrent versions never expire",
                       "detail": "On versioned buckets old versions accumulate forever without a "
                                 "NoncurrentVersionExpiration action."})
    if not rules:
        issues.append({"severity": "MEDIUM", "rule": "-",
                       "title": "No lifecycle configuration",
                       "detail": "The bucket has no lifecycle rules at all — no tiering, no "
                                 "expiration, no multipart cleanup."})

    return {"bucket": bucket, "rules": parsed, "issues": issues,
            "flow": build_flow(parsed)}


def _filter_tags(flt: dict) -> list[dict]:
    tags = []
    if "Tag" in flt:
        tags.append(flt["Tag"])
    for t in (flt.get("And") or {}).get("Tags", []):
        tags.append(t)
    return [{"key": t.get("Key"), "value": t.get("Value")} for t in tags]


def build_flow(parsed_rules: list[dict]) -> list[dict]:
    """Storage-class flow for the visualizer, one lane per enabled rule."""
    lanes = []
    for r in parsed_rules:
        if not r["enabled"]:
            continue
        stages = [{"stage": "STANDARD", "day": 0}]
        for t in sorted(r["transitions"], key=lambda t: t["days"] or 0):
            if t["storage_class"]:
                stages.append({"stage": t["storage_class"], "day": t["days"]})
        if r["expiration_days"]:
            stages.append({"stage": "EXPIRATION", "day": r["expiration_days"]})
        lanes.append({"rule": r["id"], "prefix": r["prefix"] or "(all objects)",
                      "stages": stages})
    return lanes


def simulate(db, run_id: str, rules: list[dict]) -> dict:
    """Simulate proposed rules against a local inventory run: which objects
    would transition or expire today, and the byte counts involved."""
    analysis = analyze_rules(rules)
    out = []
    for rule in analysis["rules"]:
        if not rule["enabled"]:
            continue
        prefix = rule["prefix"] or ""
        conditions = "run_id=? AND is_delete_marker=0 AND key LIKE ?"
        params: list[Any] = [run_id, f"{prefix}%"]
        stages = []
        for t in sorted(rule["transitions"], key=lambda t: t["days"] or 0):
            if not t["days"]:
                continue
            row = db.query_one(
                f"SELECT COUNT(*) n, COALESCE(SUM(size),0) b FROM inventory_objects WHERE "
                f"{conditions} AND last_modified < datetime('now', ?) AND storage_class='STANDARD'",
                params + [f"-{t['days']} days"])
            stages.append({"action": f"transition → {t['storage_class']}",
                           "after_days": t["days"],
                           "objects": row["n"], "bytes": row["b"]})
        if rule["expiration_days"]:
            row = db.query_one(
                f"SELECT COUNT(*) n, COALESCE(SUM(size),0) b FROM inventory_objects WHERE "
                f"{conditions} AND last_modified < datetime('now', ?)",
                params + [f"-{rule['expiration_days']} days"])
            stages.append({"action": "expire", "after_days": rule["expiration_days"],
                           "objects": row["n"], "bytes": row["b"]})
        out.append({"rule": rule["id"], "prefix": prefix, "stages": stages})
    return {"simulated": out, "issues": analysis["issues"],
            "note": "Simulation applies age thresholds to the selected local inventory snapshot; "
                    "actual AWS transitions occur asynchronously after the threshold."}

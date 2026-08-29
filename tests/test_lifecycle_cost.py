"""Lifecycle analysis + cost estimation."""

from s3x.services.cost_analysis import estimate_bucket_storage_cost, load_pricing
from s3x.services.lifecycle_analysis import analyze_rules, build_flow

GOOD_RULES = [{
    "ID": "tiering", "Status": "Enabled", "Filter": {"Prefix": "logs/"},
    "Transitions": [{"Days": 30, "StorageClass": "STANDARD_IA"},
                    {"Days": 90, "StorageClass": "GLACIER"}],
    "Expiration": {"Days": 365},
    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
    "NoncurrentVersionExpiration": {"NoncurrentDays": 30},
}]


def titles(analysis):
    return {i["title"] for i in analysis["issues"]}


def test_good_rules_no_major_issues():
    a = analyze_rules(GOOD_RULES, "b")
    assert "No incomplete-multipart-upload cleanup" not in titles(a)
    assert "Noncurrent versions never expire" not in titles(a)
    assert len(a["rules"]) == 1
    assert a["rules"][0]["prefix"] == "logs/"


def test_empty_rules_flagged():
    a = analyze_rules([], "b")
    assert "No lifecycle configuration" in titles(a)


def test_out_of_order_transitions():
    rules = [{"ID": "bad", "Status": "Enabled", "Filter": {},
              "Transitions": [{"Days": 10, "StorageClass": "GLACIER"},
                              {"Days": 30, "StorageClass": "STANDARD_IA"}]}]
    a = analyze_rules(rules)
    assert "Transitions out of tier order" in titles(a)


def test_overlapping_prefixes():
    rules = [{"ID": "a", "Status": "Enabled", "Filter": {"Prefix": "x/"}},
             {"ID": "b", "Status": "Enabled", "Filter": {"Prefix": "x/"}}]
    a = analyze_rules(rules)
    assert "Overlapping rules on the same prefix" in titles(a)


def test_early_ia_transition_note():
    rules = [{"ID": "e", "Status": "Enabled", "Filter": {},
              "Transitions": [{"Days": 5, "StorageClass": "STANDARD_IA"}]}]
    a = analyze_rules(rules)
    assert "IA transition before 30 days" in titles(a)


def test_flow_lanes():
    flow = build_flow(analyze_rules(GOOD_RULES)["rules"])
    assert flow[0]["stages"][0]["stage"] == "STANDARD"
    assert flow[0]["stages"][-1]["stage"] == "EXPIRATION"


def test_cost_estimate_math(tmp_env):
    pricing = {"currency": "USD", "storage_gb_month": {"STANDARD": 0.023, "GLACIER": 0.0036,
                                                       "OTHER": 0.023}}
    gb = 1024 ** 3
    est = estimate_bucket_storage_cost({"STANDARD": 100 * gb, "GLACIER": 1000 * gb}, pricing)
    assert est["monthly_total"] == round(100 * 0.023 + 1000 * 0.0036, 2)
    assert est["lines"][0]["storage_class"] == "GLACIER"  # sorted by size desc


def test_load_pricing_has_classes(tmp_env):
    pricing = load_pricing()
    assert "STANDARD" in pricing["storage_gb_month"]
    assert pricing["currency"] == "USD"

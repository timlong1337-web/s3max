"""Error classification and aws_call behavior."""

from botocore.exceptions import ClientError

from s3x.errors import AwsResult, aws_call, categorize, classify_client_error


def make_client_error(code, status=400, message="boom"):
    return ClientError(
        {"Error": {"Code": code, "Message": message},
         "ResponseMetadata": {"HTTPStatusCode": status}}, "TestOp")


def test_categorize_permission():
    assert categorize("AccessDenied") == "permission"
    assert categorize("SomeCode", 403) == "permission"


def test_categorize_families():
    assert categorize("NoSuchBucket") == "not_found"
    assert categorize("NoSuchLifecycleConfiguration") == "unconfigured"
    assert categorize("SlowDown") == "throttle"
    assert categorize("ExpiredToken") == "token"
    assert categorize("InvalidObjectState") == "state"
    assert categorize("NotImplemented") == "unsupported"
    assert categorize("Whatever") == "other"


def test_aws_call_success():
    res = aws_call(lambda: {"x": 1})
    assert res.ok and res.data == {"x": 1}


def test_aws_call_unconfigured_is_ok():
    def fail():
        raise make_client_error("NoSuchTagSet", 404)
    res = aws_call(fail, "s3:GetBucketTagging", "b")
    assert res.ok and res.unconfigured and res.data is None


def test_aws_call_denied():
    def fail():
        raise make_client_error("AccessDenied", 403)
    res = aws_call(fail, "s3:GetBucketPolicy", "b")
    assert not res.ok
    assert res.denied
    d = res.error.to_dict()
    assert d["permission_required"] is True


def test_classify_includes_operation():
    err = classify_client_error(make_client_error("NoSuchKey", 404), "s3:GetObject", "b/k")
    assert err.operation == "s3:GetObject"
    assert err.category == "not_found"


def test_result_to_dict_shape():
    res = AwsResult(ok=True, data=[1, 2])
    out = res.to_dict()
    assert out["ok"] is True and out["data"] == [1, 2]

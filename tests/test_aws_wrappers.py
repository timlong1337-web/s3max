"""AWS wrapper behavior with botocore Stubber (no real AWS calls)."""

import boto3
import pytest
from botocore.stub import Stubber

from s3x.aws import buckets as aws_buckets
from s3x.aws import objects as aws_objects
from s3x.aws import policies as aws_policies
from s3x.aws.glacier import parse_restore_header


class StubbedSM:
    """SessionManager stand-in returning one stubbed client."""

    def __init__(self, client):
        self._client = client
        self.active_region = "us-east-1"
        self.active_profile = None

    def s3(self, region=None, profile=None):
        return self._client

    def s3_for_bucket(self, bucket, profile=None):
        return self._client

    def bucket_region(self, bucket, profile=None):
        return "us-east-1"


@pytest.fixture()
def s3_stub():
    client = boto3.client("s3", region_name="us-east-1",
                          aws_access_key_id="testing", aws_secret_access_key="testing")
    with Stubber(client) as stub:
        yield StubbedSM(client), stub


def test_list_objects_page(s3_stub):
    sm, stub = s3_stub
    stub.add_response("list_objects_v2", {
        "Contents": [{"Key": "a/x.txt", "Size": 10, "ETag": '"abc"',
                      "StorageClass": "STANDARD"}],
        "CommonPrefixes": [{"Prefix": "a/sub/"}],
        "IsTruncated": True, "NextContinuationToken": "tok", "KeyCount": 2,
    }, expected_params={"Bucket": "b", "Prefix": "a/", "MaxKeys": 100,
                        "Delimiter": "/", "FetchOwner": False,
                        "OptionalObjectAttributes": ["RestoreStatus"]})
    res = aws_objects.list_objects_page(sm, "b", prefix="a/")
    assert res.ok
    assert res.data["objects"][0]["key"] == "a/x.txt"
    assert res.data["objects"][0]["etag"] == "abc"
    assert res.data["prefixes"] == ["a/sub/"]
    assert res.data["next_token"] == "tok"


def test_head_object_fields(s3_stub):
    sm, stub = s3_stub
    import datetime
    stub.add_response("head_object", {
        "ContentLength": 123, "ETag": '"e1"', "StorageClass": "GLACIER",
        "LastModified": datetime.datetime(2025, 1, 1),
        "ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "key-1",
        "Metadata": {"owner": "me"},
        "Restore": 'ongoing-request="false", expiry-date="Fri, 21 Dec 2029 00:00:00 GMT"',
    }, expected_params={"Bucket": "b", "Key": "k"})
    res = aws_objects.head_object(sm, "b", "k")
    assert res.ok
    assert res.data["size"] == 123
    assert res.data["encryption"] == "aws:kms"
    assert res.data["kms_key"] == "key-1"
    restore = parse_restore_header(res.data["restore"])
    assert restore["restored"] is True


def test_get_bucket_policy_parses_json(s3_stub):
    sm, stub = s3_stub
    stub.add_response("get_bucket_policy",
                      {"Policy": '{"Statement": []}'},
                      expected_params={"Bucket": "b"})
    res = aws_policies.get_bucket_policy(sm, "b")
    assert res.ok and res.data == {"Statement": []}


def test_get_bucket_policy_unconfigured(s3_stub):
    sm, stub = s3_stub
    stub.add_client_error("get_bucket_policy", service_error_code="NoSuchBucketPolicy",
                          http_status_code=404, expected_params={"Bucket": "b"})
    res = aws_policies.get_bucket_policy(sm, "b")
    assert res.ok and res.unconfigured


def test_versioning_denied_maps_to_permission(s3_stub):
    sm, stub = s3_stub
    stub.add_client_error("get_bucket_versioning", service_error_code="AccessDenied",
                          http_status_code=403, expected_params={"Bucket": "b"})
    res = aws_buckets.get_versioning(sm, "b")
    assert not res.ok and res.denied


def test_delete_objects_batch_shapes(s3_stub):
    sm, stub = s3_stub
    stub.add_response("delete_objects", {
        "Deleted": [{"Key": "a", "DeleteMarker": True, "VersionId": "v1"}],
        "Errors": [{"Key": "b", "Code": "AccessDenied", "Message": "no"}],
    }, expected_params={"Bucket": "bk", "Delete": {
        "Objects": [{"Key": "a"}, {"Key": "b"}], "Quiet": False}})
    res = aws_objects.delete_objects_batch(sm, "bk", [{"key": "a"}, {"key": "b"}])
    assert res.ok
    assert res.data["deleted"][0]["delete_marker"] is True
    assert res.data["errors"][0]["code"] == "AccessDenied"


def test_pagination_iterates_all_pages(s3_stub):
    sm, stub = s3_stub
    stub.add_response("list_objects_v2", {
        "Contents": [{"Key": "k1", "Size": 1}], "IsTruncated": True,
        "NextContinuationToken": "t1", "KeyCount": 1,
    }, expected_params={"Bucket": "b", "Prefix": "", "MaxKeys": 1000})
    stub.add_response("list_objects_v2", {
        "Contents": [{"Key": "k2", "Size": 2}], "IsTruncated": False, "KeyCount": 1,
    }, expected_params={"Bucket": "b", "Prefix": "", "MaxKeys": 1000,
                        "ContinuationToken": "t1"})
    keys = [o["key"] for o in aws_objects.iter_objects(sm, "b")]
    assert keys == ["k1", "k2"]


def test_restore_header_parsing():
    assert parse_restore_header(None)["restored"] is False
    ongoing = parse_restore_header('ongoing-request="true"')
    assert ongoing["ongoing"] is True and ongoing["restored"] is False

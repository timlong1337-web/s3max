import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def tmp_env(tmp_path, monkeypatch):
    """Isolated config + database for each test."""
    from s3x import config as cfg_mod
    from s3x.aws import session as session_mod
    from s3x.database import database as db_mod
    from s3x.services import jobs as jobs_mod

    monkeypatch.setenv("S3X_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("S3X_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.delenv("S3X_PROFILE", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    cfg_mod.reset_config()
    db_mod.close_db()
    session_mod.reset_session_manager()
    jobs_mod.reset_job_engine()
    yield tmp_path
    jobs_mod.reset_job_engine()
    db_mod.close_db()
    session_mod.reset_session_manager()
    cfg_mod.reset_config()


@pytest.fixture()
def db(tmp_env):
    from s3x.database.database import init_db
    return init_db()


@pytest.fixture()
def app(tmp_env):
    from s3x import create_app
    app = create_app(start_workers=False)
    app.config["TESTING"] = True
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


class FakeSessionManager:
    """Minimal SessionManager stand-in for service tests."""

    def __init__(self):
        self.active_profile = None
        self.active_region = "us-east-1"

    def identity(self, profile=None, refresh=False):
        from s3x.errors import AwsResult
        return AwsResult(ok=True, data={"account_id": "111122223333",
                                        "arn": "arn:aws:iam::111122223333:user/test",
                                        "user_id": "AIDATEST"})

    def bucket_region(self, bucket, profile=None):
        return "us-east-1"


@pytest.fixture()
def fake_sm():
    return FakeSessionManager()

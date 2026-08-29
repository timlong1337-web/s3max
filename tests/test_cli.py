"""CLI parser and command wiring."""

import pytest

from s3x.cli.cli import build_parser, main


def test_parser_buckets_list():
    args = build_parser().parse_args(["buckets", "list", "--cached"])
    assert args.cached is True and args.fn.__name__ == "cmd_buckets_list"


def test_parser_transfer_args():
    args = build_parser().parse_args([
        "transfer", "--src-bucket", "a", "--dst-bucket", "b", "--key", "k1", "--key", "k2"])
    assert args.key == ["k1", "k2"]


def test_parser_requires_command():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_parser_migration_dry_run():
    args = build_parser().parse_args([
        "migration", "--src-bucket", "a", "--dst-bucket", "b", "--dry-run"])
    assert args.dry_run


def test_cli_jobs_list_runs(tmp_env, capsys):
    rc = main(["jobs", "list", "--json"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "[]"


def test_cli_buckets_cached_empty(tmp_env, capsys):
    rc = main(["buckets", "list", "--cached", "--json"])
    assert rc == 0


def test_cli_recovery_plans(tmp_env, capsys):
    rc = main(["recovery", "plans", "--json"])
    assert rc == 0


def test_cli_checksum_missing_object(tmp_env, capsys):
    # no credentials in test env -> ok=False path, exit code 1, no traceback
    rc = main(["checksum", "verify", "no-such-bucket-s3x-test", "k"])
    assert rc == 1

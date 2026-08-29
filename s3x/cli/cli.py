"""S3X command-line interface (argparse, stdlib only).

    python -m s3x buckets list
    python -m s3x security scan
    python -m s3x inventory scan my-bucket --prefix logs/
    python -m s3x transfer --src-bucket a --dst-bucket b --key path/file
    python -m s3x migration --src-bucket a --dst-bucket b --src-prefix data/
    python -m s3x recovery plans
    python -m s3x checksum verify my-bucket path/file
    python -m s3x jobs list

The CLI drives the same service modules as the web dashboard.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from ..config import get_config, load_config
from ..logging_setup import setup_logging


def _bootstrap(args):
    load_config(args.config)
    setup_logging()
    from ..aws.session import get_session_manager
    from ..database.database import init_db
    db = init_db()
    sm = get_session_manager(db=db)
    if args.profile:
        sm.set_active(profile=args.profile)
    if args.region:
        sm.set_active(region=args.region)
    return sm, db


def _engine(sm, db):
    from ..services.handlers import register_all
    from ..services.jobs import get_job_engine
    engine = get_job_engine(db)
    register_all(engine, sm, db)
    engine.start()
    return engine


def _emit(data, as_json: bool):
    if as_json:
        print(json.dumps(data, indent=2, default=str))
        return
    if isinstance(data, list) and data and isinstance(data[0], dict):
        cols = list(data[0].keys())
        widths = {c: max(len(str(c)), *(len(str(r.get(c, ""))) for r in data)) for c in cols}
        print("  ".join(str(c).upper().ljust(min(widths[c], 40)) for c in cols))
        for r in data:
            print("  ".join(str(r.get(c, ""))[:40].ljust(min(widths[c], 40)) for c in cols))
    else:
        print(json.dumps(data, indent=2, default=str))


def _wait_for_job(engine, db, job_id: str, as_json: bool) -> int:
    from ..database.models import JobStore
    store = JobStore(db)
    spinner = "|/-\\"
    i = 0
    while True:
        job = store.get(job_id)
        if job is None:
            print("job vanished", file=sys.stderr)
            return 1
        if job["status"] in ("completed", "failed", "cancelled", "paused"):
            if as_json:
                _emit(job, True)
            else:
                print(f"\r{job['status'].upper()}: {job['title']}"
                      f" ({job['done_items']}/{job['total_items']} items)"
                      + " " * 20)
                if job.get("error"):
                    print("error:", job["error"], file=sys.stderr)
                if job.get("result") is not None:
                    _emit(job["result"], True)
            return 0 if job["status"] == "completed" else 1
        if not as_json:
            pct = int((job["progress"] or 0) * 100)
            text = (job.get("progress_text") or "")[:60]
            sys.stderr.write(f"\r{spinner[i % 4]} {pct:3d}% {text}".ljust(76))
            sys.stderr.flush()
        i += 1
        time.sleep(0.4)


# ------------------------------------------------------------- commands -----

def cmd_buckets_list(args) -> int:
    sm, db = _bootstrap(args)
    if args.cached:
        from ..services.discovery import list_cached_buckets
        rows = list_cached_buckets(db, sm.active_profile or "__default__")
        _emit([{k: r.get(k) for k in ("name", "region", "versioning", "encryption_type",
                                       "public_access", "risk_level", "object_count",
                                       "total_bytes")} for r in rows], args.json)
        return 0
    from ..aws.buckets import list_buckets
    res = list_buckets(sm)
    if not res.ok:
        _emit(res.to_dict(), True)
        return 1
    _emit(res.data, args.json)
    return 0


def cmd_buckets_discover(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    job_id = engine.submit("discovery", "CLI bucket discovery",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile,
                                   "with_metrics": not args.no_metrics})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_security_scan(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    job_id = engine.submit("security_scan", "CLI security scan",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_security_findings(args) -> int:
    sm, db = _bootstrap(args)
    from ..database.models import FindingStore
    store = FindingStore(db)
    scan = store.latest_scan(sm.active_profile or "__default__")
    if not scan:
        print("No completed scan. Run: python -m s3x security scan", file=sys.stderr)
        return 1
    rows = store.findings(scan["id"], severity=args.severity, limit=args.limit)
    _emit([{k: f.get(k) for k in ("severity", "confidence", "resource", "rule_id", "title")}
           for f in rows], args.json)
    return 0


def cmd_inventory_scan(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    job_id = engine.submit("inventory", f"CLI inventory {args.bucket}",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile, "bucket": args.bucket,
                                   "prefix": args.prefix,
                                   "include_versions": args.versions})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_inventory_runs(args) -> int:
    _, db = _bootstrap(args)
    from ..services.inventory import list_runs
    _emit(list_runs(db, None), args.json)
    return 0


def cmd_transfer(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    items = [{"src_bucket": args.src_bucket, "src_key": k,
              "dst_bucket": args.dst_bucket,
              "dst_key": (args.dst_key or k)} for k in args.key]
    job_id = engine.submit("transfer", f"CLI transfer {len(items)} object(s)",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile, "items": items,
                                   "verify": not args.no_verify})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_migration(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    spec = {"src_bucket": args.src_bucket, "src_prefix": args.src_prefix,
            "dst_bucket": args.dst_bucket, "dst_prefix": args.dst_prefix,
            "incremental": args.incremental, "verify": not args.no_verify}
    if args.regex:
        spec["regex"] = args.regex
    if args.dry_run:
        from ..services.migration import preview_migration
        _emit(preview_migration(sm, spec), True)
        return 0
    job_id = engine.submit("migration",
                           f"CLI migration {args.src_bucket} -> {args.dst_bucket}",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile, "spec": spec})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_recovery_plans(args) -> int:
    sm, db = _bootstrap(args)
    from ..services.recovery import list_plans
    _emit(list_plans(db, sm.active_profile or "__default__"), args.json)
    return 0


def cmd_recovery_execute(args) -> int:
    sm, db = _bootstrap(args)
    engine = _engine(sm, db)
    if not args.confirm:
        from ..services.recovery import get_plan
        plan = get_plan(db, args.plan_id)
        if not plan:
            print("Plan not found", file=sys.stderr)
            return 1
        print(f"DRY RUN — plan {plan['id']}: {plan['kind']} on {plan['bucket']}, "
              f"{plan['item_count']} item(s), est cost ${plan['est_cost'] or 0:.2f}. "
              f"Re-run with --confirm to execute.")
        return 0
    job_id = engine.submit("recovery", f"CLI recovery {args.plan_id}",
                           profile=sm.active_profile,
                           params={"profile": sm.active_profile, "plan_id": args.plan_id})
    return _wait_for_job(engine, db, job_id, args.json)


def cmd_checksum_verify(args) -> int:
    sm, db = _bootstrap(args)
    from ..services.checksum import verify_object
    res = verify_object(sm, args.bucket, args.key, args.version,
                        max_bytes=args.max_bytes)
    _emit(res, True)
    return 0 if res.get("ok") and res.get("overall") != "mismatch" else 1


def cmd_jobs_list(args) -> int:
    _, db = _bootstrap(args)
    from ..database.models import JobStore
    rows = JobStore(db).list(status=args.status, limit=args.limit)
    _emit([{k: j.get(k) for k in ("id", "kind", "status", "title", "progress",
                                   "created_at")} for j in rows], args.json)
    return 0


def cmd_serve(args) -> int:
    from s3x import create_app
    app = create_app(config_path=args.config)
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", help="AWS profile to use")
    common.add_argument("--region", help="AWS region")
    common.add_argument("--config", help="Path to config JSON")
    common.add_argument("--json", action="store_true", help="JSON output")

    p = argparse.ArgumentParser(prog="s3x", description="S3X — S3 management platform CLI")
    sub = p.add_subparsers(dest="command", required=True)

    bk = sub.add_parser("buckets", help="Bucket operations").add_subparsers(
        dest="sub", required=True)
    b1 = bk.add_parser("list", help="List buckets", parents=[common])
    b1.add_argument("--cached", action="store_true", help="Use local cache")
    b1.set_defaults(fn=cmd_buckets_list)
    b2 = bk.add_parser("discover", help="Run discovery + enrichment", parents=[common])
    b2.add_argument("--no-metrics", action="store_true")
    b2.set_defaults(fn=cmd_buckets_discover)

    sec = sub.add_parser("security", help="Security auditing").add_subparsers(
        dest="sub", required=True)
    s1 = sec.add_parser("scan", help="Run a full security scan", parents=[common])
    s1.set_defaults(fn=cmd_security_scan)
    s2 = sec.add_parser("findings", help="Show latest findings", parents=[common])
    s2.add_argument("--severity")
    s2.add_argument("--limit", type=int, default=100)
    s2.set_defaults(fn=cmd_security_findings)

    inv = sub.add_parser("inventory", help="Inventory operations").add_subparsers(
        dest="sub", required=True)
    i1 = inv.add_parser("scan", help="Scan a bucket into local inventory", parents=[common])
    i1.add_argument("bucket")
    i1.add_argument("--prefix", default="")
    i1.add_argument("--versions", action="store_true")
    i1.set_defaults(fn=cmd_inventory_scan)
    i2 = inv.add_parser("runs", help="List inventory runs", parents=[common])
    i2.set_defaults(fn=cmd_inventory_runs)

    tr = sub.add_parser("transfer", help="Copy objects S3 -> S3", parents=[common])
    tr.add_argument("--src-bucket", required=True)
    tr.add_argument("--dst-bucket", required=True)
    tr.add_argument("--key", action="append", required=True,
                    help="Object key (repeatable)")
    tr.add_argument("--dst-key")
    tr.add_argument("--no-verify", action="store_true")
    tr.set_defaults(fn=cmd_transfer)

    mg = sub.add_parser("migration", help="Prefix-level migration", parents=[common])
    mg.add_argument("--src-bucket", required=True)
    mg.add_argument("--dst-bucket", required=True)
    mg.add_argument("--src-prefix", default="")
    mg.add_argument("--dst-prefix", default="")
    mg.add_argument("--regex")
    mg.add_argument("--incremental", action="store_true")
    mg.add_argument("--no-verify", action="store_true")
    mg.add_argument("--dry-run", action="store_true")
    mg.set_defaults(fn=cmd_migration)

    rc = sub.add_parser("recovery", help="Recovery plans").add_subparsers(
        dest="sub", required=True)
    r1 = rc.add_parser("plans", help="List recovery plans", parents=[common])
    r1.set_defaults(fn=cmd_recovery_plans)
    r2 = rc.add_parser("execute", help="Execute a recovery plan", parents=[common])
    r2.add_argument("plan_id")
    r2.add_argument("--confirm", action="store_true")
    r2.set_defaults(fn=cmd_recovery_execute)

    ck = sub.add_parser("checksum", help="Checksum operations").add_subparsers(
        dest="sub", required=True)
    c1 = ck.add_parser("verify", help="Verify an object's checksums", parents=[common])
    c1.add_argument("bucket")
    c1.add_argument("key")
    c1.add_argument("--version")
    c1.add_argument("--max-bytes", type=int, default=5 * 1024 ** 3)
    c1.set_defaults(fn=cmd_checksum_verify)

    jb = sub.add_parser("jobs", help="Job records").add_subparsers(
        dest="sub", required=True)
    j1 = jb.add_parser("list", help="List jobs", parents=[common])
    j1.add_argument("--status")
    j1.add_argument("--limit", type=int, default=50)
    j1.set_defaults(fn=cmd_jobs_list)

    sv = sub.add_parser("serve", help="Run the web dashboard", parents=[common])
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=5000)
    sv.set_defaults(fn=cmd_serve)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130

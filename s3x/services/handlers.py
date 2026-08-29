"""Registry wiring job kinds to their handlers.

Shared by the Flask app and the CLI so both surfaces run identical logic.
"""

from __future__ import annotations

import logging

from ..aws.session import SessionManager
from ..database.database import Database
from . import benchmarking, discovery, inventory, migration, recovery, security
from . import checksum as checksum_svc
from . import transfer as transfer_svc
from .jobs import JobContext, JobEngine

log = logging.getLogger("s3x.handlers")


def register_all(engine: JobEngine, sm: SessionManager, db: Database) -> None:
    def _profile(ctx: JobContext):
        p = ctx.params.get("profile")
        return None if p in (None, "", "__default__") else p

    def discovery_handler(ctx: JobContext):
        def cb(done, total):
            ctx.progress(fraction=done / max(total, 1), done_items=done, total_items=total,
                         text=f"Enriching bucket {done}/{total}")
        return discovery.discover_buckets(
            sm, db, _profile(ctx), with_metrics=ctx.params.get("with_metrics", True),
            progress_cb=cb, checkpoint=ctx.checkpoint)

    def inventory_handler(ctx: JobContext):
        run_id = ctx.params.get("run_id")
        if not run_id:
            run_id = inventory.start_inventory_run(
                db, _profile(ctx), ctx.params["bucket"], ctx.params.get("prefix", ""),
                ctx.params.get("include_versions", False))
            ctx.store.db.execute("UPDATE jobs SET params_json=json_set(params_json,'$.run_id',?) "
                                 "WHERE id=?", (run_id, ctx.job_id))
        stats = inventory.scan_bucket(sm, db, run_id, ctx)
        return {"run_id": run_id, **stats}

    def security_handler(ctx: JobContext):
        return security.scan_account(sm, db, _profile(ctx), ctx=ctx)

    def transfer_handler(ctx: JobContext):
        engine_ = transfer_svc.TransferEngine(sm, db, _profile(ctx))
        items = ctx.params.get("items")
        if items and transfer_svc.item_stats(db, ctx.job_id)["total"] == 0:
            transfer_svc.add_items(db, ctx.job_id, items)
        return engine_.run_job(ctx, verify=ctx.params.get("verify", True))

    def migration_handler(ctx: JobContext):
        return migration.run_migration_job(sm, db, ctx)

    def recovery_handler(ctx: JobContext):
        return recovery.execute_plan_job(sm, db, ctx)

    def benchmark_handler(ctx: JobContext):
        return benchmarking.run_benchmark_job(sm, db, ctx)

    def checksum_handler(ctx: JobContext):
        items = ctx.params.get("items", [])
        profile = _profile(ctx)
        results = []
        for i, it in enumerate(items):
            ctx.checkpoint()
            ctx.progress(fraction=i / max(len(items), 1), text=f"Verifying {it['key']}",
                         total_items=len(items), done_items=i)
            res = checksum_svc.verify_object(
                sm, it["bucket"], it["key"], it.get("version_id"),
                profile=profile, max_bytes=ctx.params.get("max_bytes", 5 * 1024 ** 3))
            results.append({"key": it["key"], "bucket": it["bucket"],
                            "overall": res.get("overall", "error"),
                            "detail": res.get("results"),
                            "error": res.get("error")})
        mismatches = sum(1 for r in results if r["overall"] == "mismatch")
        if mismatches:
            ctx.event(f"{mismatches} checksum mismatch(es) detected", "ERROR")
        return {"verified": sum(1 for r in results if r["overall"] == "verified"),
                "mismatches": mismatches, "items": results}

    def mpu_cleanup_handler(ctx: JobContext):
        return transfer_svc.cleanup_abandoned_uploads(
            sm, ctx.params["bucket"], ctx.params.get("older_than_days", 7),
            dry_run=ctx.params.get("dry_run", True), profile=_profile(ctx))

    engine.register("discovery", discovery_handler)
    engine.register("inventory", inventory_handler)
    engine.register("security_scan", security_handler)
    engine.register("transfer", transfer_handler)
    engine.register("migration", migration_handler)
    engine.register("recovery", recovery_handler)
    engine.register("benchmark", benchmark_handler)
    engine.register("checksum", checksum_handler)
    engine.register("mpu_cleanup", mpu_cleanup_handler)

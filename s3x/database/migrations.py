"""Versioned SQLite schema migrations for S3X.

Each migration is a list of SQL statements. The schema_version pragma tracks
which migrations have been applied so upgrades are incremental and idempotent.
"""

MIGRATIONS: list[list[str]] = [
    # v1 — initial schema
    [
        """CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )""",
        """CREATE TABLE IF NOT EXISTS profiles (
            name TEXT PRIMARY KEY,
            account_id TEXT,
            account_alias TEXT,
            default_region TEXT,
            arn TEXT,
            last_verified_at TEXT,
            status TEXT DEFAULT 'unknown'
        )""",
        """CREATE TABLE IF NOT EXISTS buckets_cache (
            profile TEXT NOT NULL,
            name TEXT NOT NULL,
            region TEXT,
            created_at TEXT,
            bucket_type TEXT DEFAULT 'general',
            versioning TEXT,
            encryption_type TEXT,
            kms_key TEXT,
            public_access TEXT,
            bpa_json TEXT,
            object_lock TEXT,
            replication INTEGER,
            lifecycle_rules INTEGER,
            logging_enabled INTEGER,
            website_enabled INTEGER,
            policy_present INTEGER,
            tags_json TEXT,
            object_count INTEGER,
            total_bytes INTEGER,
            risk_score INTEGER,
            risk_level TEXT,
            errors_json TEXT,
            refreshed_at TEXT,
            PRIMARY KEY (profile, name)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_buckets_cache_region ON buckets_cache(profile, region)",
        """CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            profile TEXT,
            params_json TEXT,
            progress REAL DEFAULT 0,
            progress_text TEXT,
            total_items INTEGER DEFAULT 0,
            done_items INTEGER DEFAULT 0,
            failed_items INTEGER DEFAULT 0,
            total_bytes INTEGER DEFAULT 0,
            done_bytes INTEGER DEFAULT 0,
            result_json TEXT,
            error TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            started_at TEXT,
            finished_at TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status)",
        "CREATE INDEX IF NOT EXISTS ix_jobs_kind ON jobs(kind, created_at)",
        """CREATE TABLE IF NOT EXISTS job_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            ts TEXT NOT NULL DEFAULT (datetime('now')),
            level TEXT NOT NULL DEFAULT 'INFO',
            message TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_job_events_job ON job_events(job_id, id)",
        """CREATE TABLE IF NOT EXISTS transfer_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            src_bucket TEXT, src_key TEXT, src_version TEXT,
            dst_bucket TEXT, dst_key TEXT,
            size INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            retries INTEGER DEFAULT 0,
            checksum_status TEXT,
            error TEXT,
            etag TEXT,
            updated_at TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS ix_transfer_items_job ON transfer_items(job_id, status)",
        """CREATE TABLE IF NOT EXISTS inventory_runs (
            id TEXT PRIMARY KEY,
            profile TEXT,
            bucket TEXT NOT NULL,
            prefix TEXT DEFAULT '',
            include_versions INTEGER DEFAULT 0,
            status TEXT DEFAULT 'running',
            object_count INTEGER DEFAULT 0,
            total_bytes INTEGER DEFAULT 0,
            version_count INTEGER DEFAULT 0,
            delete_markers INTEGER DEFAULT 0,
            started_at TEXT DEFAULT (datetime('now')),
            finished_at TEXT,
            error TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS inventory_objects (
            run_id TEXT NOT NULL,
            bucket TEXT NOT NULL,
            key TEXT NOT NULL,
            version_id TEXT DEFAULT '',
            is_latest INTEGER DEFAULT 1,
            is_delete_marker INTEGER DEFAULT 0,
            size INTEGER DEFAULT 0,
            etag TEXT,
            storage_class TEXT,
            last_modified TEXT,
            owner TEXT,
            checksum_algorithm TEXT,
            PRIMARY KEY (run_id, key, version_id)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_inv_obj_size ON inventory_objects(run_id, size)",
        "CREATE INDEX IF NOT EXISTS ix_inv_obj_class ON inventory_objects(run_id, storage_class)",
        "CREATE INDEX IF NOT EXISTS ix_inv_obj_modified ON inventory_objects(run_id, last_modified)",
        """CREATE TABLE IF NOT EXISTS findings (
            id TEXT PRIMARY KEY,
            scan_id TEXT NOT NULL,
            profile TEXT,
            rule_id TEXT NOT NULL,
            severity TEXT NOT NULL,
            confidence TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            resource TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            evidence_json TEXT,
            remediation TEXT,
            status TEXT DEFAULT 'open',
            created_at TEXT DEFAULT (datetime('now'))
        )""",
        "CREATE INDEX IF NOT EXISTS ix_findings_scan ON findings(scan_id, severity)",
        "CREATE INDEX IF NOT EXISTS ix_findings_resource ON findings(resource)",
        """CREATE TABLE IF NOT EXISTS security_scans (
            id TEXT PRIMARY KEY,
            profile TEXT,
            scope TEXT,
            status TEXT DEFAULT 'running',
            buckets_scanned INTEGER DEFAULT 0,
            critical INTEGER DEFAULT 0, high INTEGER DEFAULT 0,
            medium INTEGER DEFAULT 0, low INTEGER DEFAULT 0, info INTEGER DEFAULT 0,
            score INTEGER,
            started_at TEXT DEFAULT (datetime('now')),
            finished_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL DEFAULT (datetime('now')),
            app_user TEXT,
            profile TEXT,
            account_id TEXT,
            operation TEXT NOT NULL,
            resource TEXT,
            result TEXT,
            job_id TEXT,
            operation_id TEXT,
            details_json TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log(ts)",
        """CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            format TEXT NOT NULL,
            path TEXT NOT NULL,
            profile TEXT,
            summary_json TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )""",
        """CREATE TABLE IF NOT EXISTS benchmarks (
            id TEXT PRIMARY KEY,
            profile TEXT,
            bucket TEXT,
            operation TEXT,
            object_size INTEGER,
            object_count INTEGER,
            concurrency INTEGER,
            part_size INTEGER,
            region TEXT,
            latency_ms_avg REAL, latency_ms_p50 REAL, latency_ms_p95 REAL, latency_ms_p99 REAL,
            throughput_mbps REAL,
            requests_per_sec REAL,
            failures INTEGER DEFAULT 0,
            retries INTEGER DEFAULT 0,
            samples_json TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )""",
        """CREATE TABLE IF NOT EXISTS recovery_plans (
            id TEXT PRIMARY KEY,
            profile TEXT,
            bucket TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT DEFAULT 'draft',
            items_json TEXT,
            item_count INTEGER DEFAULT 0,
            total_bytes INTEGER DEFAULT 0,
            est_cost REAL,
            conflicts_json TEXT,
            job_id TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            executed_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS object_meta_cache (
            profile TEXT, bucket TEXT, key TEXT, version_id TEXT DEFAULT '',
            meta_json TEXT, refreshed_at TEXT,
            PRIMARY KEY (profile, bucket, key, version_id)
        )""",
    ],
]


def apply_migrations(conn) -> int:
    """Apply pending migrations; returns resulting schema version."""
    cur = conn.execute("PRAGMA user_version")
    version = cur.fetchone()[0]
    for idx, statements in enumerate(MIGRATIONS, start=1):
        if idx <= version:
            continue
        for stmt in statements:
            conn.execute(stmt)
        conn.execute(f"PRAGMA user_version = {idx}")
        conn.commit()
    return len(MIGRATIONS)

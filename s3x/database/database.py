"""SQLite access layer.

A single ``Database`` object owns the file path and hands out short-lived,
per-thread connections (SQLite connections are not thread-safe by default and
the job engine runs many workers). WAL mode keeps readers non-blocking while
background jobs write.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from ..config import get_config
from .migrations import apply_migrations

log = logging.getLogger("s3x.db")

_local = threading.local()
_db_singleton: "Database | None" = None
_singleton_lock = threading.Lock()


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            apply_migrations(conn)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(_local, "conn_" + str(id(self)), None)
        if conn is None:
            conn = self.connect()
            setattr(_local, "conn_" + str(id(self)), conn)
        return conn

    # -- convenience helpers -------------------------------------------------

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self._conn().execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        conn = self._conn()
        conn.execute("BEGIN")
        try:
            conn.executemany(sql, rows)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        cur = self.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        cur = self.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        cur = self.execute(sql, params)
        row = cur.fetchone()
        return row[0] if row else None

    # -- settings ------------------------------------------------------------

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value FROM app_settings WHERE key=?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (json.JSONDecodeError, TypeError):
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO app_settings(key, value, updated_at) VALUES(?, ?, datetime('now')) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value)),
        )

    def close_thread_connection(self) -> None:
        conn = getattr(_local, "conn_" + str(id(self)), None)
        if conn is not None:
            conn.close()
            setattr(_local, "conn_" + str(id(self)), None)


def init_db(path: str | Path | None = None) -> Database:
    """Create (or return) the process-wide Database instance."""
    global _db_singleton
    with _singleton_lock:
        if _db_singleton is None or path is not None:
            _db_singleton = Database(path or get_config().database_path)
        return _db_singleton


def get_db() -> Database:
    return init_db()


def close_db() -> None:
    global _db_singleton
    with _singleton_lock:
        if _db_singleton is not None:
            _db_singleton.close_thread_connection()
            _db_singleton = None

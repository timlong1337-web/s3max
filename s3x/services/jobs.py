"""Lightweight background job engine.

Pure standard library: a bounded ThreadPoolExecutor drains a queue of job
callables; state lives in SQLite so jobs survive restarts (interrupted jobs
come back as 'paused' and can be resumed where the handler supports it).

Job handlers receive a ``JobContext`` giving them progress reporting,
event logging, and cooperative cancellation/pause checkpoints.
"""

from __future__ import annotations

import logging
import queue
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..config import get_config
from ..database.database import Database
from ..database.models import JobStore

log = logging.getLogger("s3x.jobs")


class JobCancelled(Exception):
    pass


class JobPaused(Exception):
    pass


class JobContext:
    def __init__(self, engine: "JobEngine", job_id: str):
        self.engine = engine
        self.job_id = job_id
        self.store = JobStore(engine.db)
        self._last_progress: float = -1.0

    # -- control ------------------------------------------------------------

    def checkpoint(self) -> None:
        """Handlers call this between units of work; raises to stop cleanly."""
        state = self.engine.control_state(self.job_id)
        if state == "cancel":
            raise JobCancelled()
        if state == "pause":
            raise JobPaused()

    # -- reporting ----------------------------------------------------------

    def progress(self, fraction: float | None = None, text: str | None = None, **counters) -> None:
        if fraction is not None:
            fraction = max(0.0, min(1.0, fraction))
            # avoid write amplification for tiny increments
            if abs(fraction - self._last_progress) < 0.002 and text is None and not counters:
                return
            self._last_progress = fraction
        self.store.update_progress(self.job_id, progress=fraction, text=text, **counters)

    def event(self, message: str, level: str = "INFO") -> None:
        self.store.add_event(self.job_id, message, level)

    @property
    def params(self) -> dict:
        job = self.store.get(self.job_id)
        return job["params"] if job else {}


JobHandler = Callable[[JobContext], Any]


class JobEngine:
    """Process-wide job runner. Register handlers by kind, submit jobs by id."""

    def __init__(self, db: Database, workers: int | None = None):
        self.db = db
        self.store = JobStore(db)
        self.workers = workers or get_config().job_workers
        self._handlers: dict[str, JobHandler] = {}
        self._controls: dict[str, str] = {}  # job_id -> 'cancel' | 'pause'
        self._lock = threading.Lock()
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._executor: ThreadPoolExecutor | None = None
        self._started = False
        # startup hygiene: anything 'running' from a dead process is paused
        interrupted = self.store.mark_interrupted_running_jobs()
        if interrupted:
            log.info("Marked %d interrupted jobs as paused", interrupted)

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._executor = ThreadPoolExecutor(
                max_workers=self.workers, thread_name_prefix="s3x-job")
            for _ in range(self.workers):
                self._executor.submit(self._worker_loop)
            self._started = True

    def shutdown(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
        for _ in range(self.workers):
            self._queue.put("__stop__")
        if self._executor:
            self._executor.shutdown(wait=False)

    # -- registration / submission ------------------------------------------

    def register(self, kind: str, handler: JobHandler) -> None:
        self._handlers[kind] = handler

    def submit(self, kind: str, title: str, profile: str | None = None,
               params: dict | None = None) -> str:
        if kind not in self._handlers:
            raise ValueError(f"No handler registered for job kind '{kind}'")
        job_id = self.store.create(kind, title, profile, params)
        self.start()
        self._queue.put(job_id)
        return job_id

    def resume(self, job_id: str) -> bool:
        job = self.store.get(job_id)
        if not job or job["status"] not in ("paused", "failed"):
            return False
        if job["kind"] not in self._handlers:
            return False
        with self._lock:
            self._controls.pop(job_id, None)
        self.store.set_status(job_id, "queued")
        self.start()
        self._queue.put(job_id)
        return True

    def retry(self, job_id: str) -> bool:
        return self.resume(job_id)

    # -- control ------------------------------------------------------------

    def cancel(self, job_id: str) -> None:
        with self._lock:
            self._controls[job_id] = "cancel"
        job = self.store.get(job_id)
        if job and job["status"] == "queued":
            self.store.set_status(job_id, "cancelled")

    def pause(self, job_id: str) -> None:
        with self._lock:
            self._controls[job_id] = "pause"

    def control_state(self, job_id: str) -> str | None:
        with self._lock:
            return self._controls.get(job_id)

    # -- worker -------------------------------------------------------------

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id == "__stop__":
                return
            self._run_job(job_id)

    def _run_job(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if not job or job["status"] not in ("queued",):
            return
        handler = self._handlers.get(job["kind"])
        if handler is None:
            self.store.set_status(job_id, "failed", f"No handler for kind {job['kind']}")
            return
        ctx = JobContext(self, job_id)
        self.store.set_status(job_id, "running")
        ctx.event(f"Job started ({job['kind']})")
        try:
            result = handler(ctx)
            if result is not None:
                self.store.set_result(job_id, result)
            self.store.update_progress(job_id, progress=1.0)
            self.store.set_status(job_id, "completed")
            ctx.event("Job completed")
        except JobCancelled:
            self.store.set_status(job_id, "cancelled")
            ctx.event("Job cancelled by user", "WARNING")
        except JobPaused:
            self.store.set_status(job_id, "paused")
            ctx.event("Job paused", "WARNING")
        except Exception as exc:  # noqa: BLE001 — job isolation boundary
            log.exception("Job %s failed", job_id)
            self.store.set_status(job_id, "failed", f"{type(exc).__name__}: {exc}")
            ctx.event(f"Job failed: {type(exc).__name__}: {exc}", "ERROR")
            ctx.event(traceback.format_exc()[-2000:], "DEBUG")
        finally:
            with self._lock:
                self._controls.pop(job_id, None)
            self.db.close_thread_connection()


_engine: JobEngine | None = None
_engine_lock = threading.Lock()


def get_job_engine(db: Database | None = None) -> JobEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            if db is None:
                from ..database.database import get_db
                db = get_db()
            _engine = JobEngine(db)
        return _engine


def reset_job_engine() -> None:
    global _engine
    with _engine_lock:
        if _engine is not None:
            _engine.shutdown()
        _engine = None

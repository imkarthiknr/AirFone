"""Scheduled jobs and the lock that keeps two runs from overlapping.

Jobs can start from three places: the in-process loop (every JOBS_INTERVAL_MINUTES while the
app is awake), an admin pressing "Run now", and the outside scheduler calling
POST /api/v1/jobs/run (so they still run on hosts that put idle apps to sleep). Each job is
idempotent, and `job_lock` makes sure only one run is active at a time, even across
processes or instances: a Postgres advisory lock, a MySQL named lock, or, for SQLite (one
process only), an in-process lock.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import audit, lifecycle, notifications, sessions

_LOCK_NAME = "airfone_jobs"
_LOCK_KEY = 0x41_49_52_46  # "AIRF": any fixed 64-bit number works for pg advisory locks
_process_lock = threading.Lock()


@dataclass
class JobsReport:
    ran: bool = True  # False when another run already held the lock
    renewed: int = 0
    renewal_failed: int = 0
    reminders: int = 0
    emails_retried: int = 0
    demo_reset: bool = False
    records_purged: int = 0


@contextmanager
def job_lock(engine: Engine) -> Iterator[bool]:
    """Yield True if this caller holds the jobs lock, False if another run has it."""
    if not _process_lock.acquire(blocking=False):
        yield False
        return
    try:
        dialect = engine.dialect.name
        if dialect not in ("postgresql", "mysql"):
            yield True
            return
        # Hold the lock on its own connection: the jobs' session commits many times and may
        # hand its connection back to the pool in between.
        with engine.connect() as conn:
            if dialect == "postgresql":
                got = conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCK_KEY})
            else:
                got = conn.scalar(text("SELECT GET_LOCK(:n, 0)"), {"n": _LOCK_NAME}) == 1
            try:
                yield bool(got)
            finally:
                if got:
                    if dialect == "postgresql":
                        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
                    else:
                        conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": _LOCK_NAME})
                conn.commit()
    finally:
        _process_lock.release()


def run_all(db: Session, *, reset_demo: bool = False) -> JobsReport:
    """Run every scheduled job once, unless another run is already in progress."""
    from app.seed import reset_demo_data  # seed imports services; import late

    with job_lock(db.get_bind()) as held:
        if not held:
            return JobsReport(ran=False)
        report = JobsReport()
        if reset_demo:
            reset_demo_data(db)
            report.demo_reset = True
        r = lifecycle.run(db)
        report.renewed, report.renewal_failed, report.reminders = (
            r.renewed,
            r.renewal_failed,
            r.reminders,
        )
        report.emails_retried = notifications.retry_failed(db)
        days = get_settings().audit_retention_days
        report.records_purged = audit.purge_older_than(db, days) + sessions.purge(db, days)
        return report

"""Run NetPilot's periodic jobs without Celery beat / a broker (single-container hosts such as Render's free plan).

    python manage.py run_scheduler            # loop forever
    python manage.py run_scheduler --once     # run everything due once (useful in cron)

Uses the same schedule as Celery beat (settings.CELERY_BEAT_SCHEDULE).

- Jobs run side by side in a small pool, so a slow job (e.g. polling a router that doesn't answer) never holds up
  cut-offs, payment checks or anything else. A job never overlaps with itself: if it's still running when it's due
  again, that round is skipped.
- Every job reports how it went. A job that fails 3 times in a row, or takes far longer than its interval, raises an
  operations alert for the owner; the alert closes itself when the job works again. The latest state of every job
  is kept in SystemSetting "scheduler.jobs" (shown on Admin → Go live & health).
- Set NETPILOT_SCHEDULER_SKIP to a comma-separated list of schedule names to leave out.
"""
import importlib
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

log = logging.getLogger("netpilot.scheduler")
FAIL_ALERT_AFTER = 3


class JobBook:
    """Thread-safe record of each job's last run, used for alerts and the health page."""

    def __init__(self, names):
        self.lock = threading.Lock()
        self.jobs = {n: {"runs": 0, "failures_in_a_row": 0, "last_ok": None, "last_error": "", "last_seconds": None,
                         "running": False} for n in names}

    def snapshot(self):
        with self.lock:
            return {n: dict(v) for n, v in self.jobs.items()}


def _run_job(name, spec, interval, book):
    from django.utils import timezone

    from apps.core import security_alerts

    close_old_connections()
    started = time.monotonic()
    error = ""
    try:
        module, _, func = spec["task"].rpartition(".")
        task = getattr(importlib.import_module(module), func)
        (task.run if hasattr(task, "run") else task)()
    except Exception as exc:  # noqa: BLE001 - keep the other jobs running
        error = f"{type(exc).__name__}: {exc}"[:300]
        log.exception("Scheduled job %s failed", name)
    finally:
        took = round(time.monotonic() - started, 1)
        with book.lock:
            j = book.jobs[name]
            j["running"] = False
            j["runs"] += 1
            j["last_seconds"] = took
            if error:
                j["failures_in_a_row"] += 1
                j["last_error"] = error
            else:
                j["failures_in_a_row"] = 0
                j["last_ok"] = timezone.now().isoformat()
            fails = j["failures_in_a_row"]
        try:
            code = f"ops.job_failing.{name}"
            if error and fails >= FAIL_ALERT_AFTER:
                security_alerts.record(code=code, severity="critical", kind="operations",
                                       title=f"Automatic job '{name}' keeps failing",
                                       detail=f"Failed {fails} times in a row. Last error: {error}",
                                       actor_label="NetPilot automatic check")
            elif not error:
                _close_alert(code, f"Job '{name}' is working again.")
            slow = f"ops.job_slow.{name}"
            if took > max(60.0, interval * 3):
                security_alerts.record(code=slow, severity="warning", kind="operations",
                                       title=f"Automatic job '{name}' is running slowly",
                                       detail=f"The last run took {took:.0f} s (it's meant to run every {interval:.0f} s). "
                                              "Other jobs aren't held up, but this one's results arrive late.",
                                       actor_label="NetPilot automatic check")
            else:
                _close_alert(slow, f"Job '{name}' is back to normal speed.")
        except Exception:  # noqa: BLE001
            log.exception("Couldn't record the result of job %s", name)
        close_old_connections()


def _close_alert(code, note):
    from django.utils import timezone

    from apps.core.models import SecurityAlert

    for a in SecurityAlert.objects.filter(code=code, acknowledged_at__isnull=True):
        a.acknowledged_at = timezone.now()
        a.detail = f"{a.detail} — Resolved automatically: {note}"[:2000]
        a.save(update_fields=["acknowledged_at", "detail"])


class Command(BaseCommand):
    help = "Run periodic jobs in-process (for hosts without a Celery worker)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    LOCK_KEY = 74_656_331  # any fixed number; shared by every NetPilot scheduler on this database

    def _hold_single_runner_lock(self):
        """Only one scheduler may run against the database at a time. During a deploy the old and the new server
        overlap for a minute or two; without this, both would send reminders, cut-offs and messages. The lock is
        held by a dedicated connection for as long as this process lives and is freed automatically when it stops."""
        import psycopg

        db = settings.DATABASES["default"]
        waited = False
        while True:
            try:
                self._lock_conn = psycopg.connect(dbname=db["NAME"], user=db.get("USER") or None, password=db.get("PASSWORD") or None,
                                                  host=db.get("HOST") or None, port=db.get("PORT") or None, autocommit=True,
                                                  **{k: v for k, v in (db.get("OPTIONS") or {}).items() if k in ("sslmode", "sslrootcert", "connect_timeout")})
                got = self._lock_conn.execute("SELECT pg_try_advisory_lock(%s)", (self.LOCK_KEY,)).fetchone()[0]
            except psycopg.Error as exc:
                log.warning("Scheduler lock check failed (%s); running without it", exc)
                return
            if got:
                if waited:
                    self.stdout.write("The previous scheduler has stopped; taking over.")
                return
            self._lock_conn.close()
            if not waited:
                self.stdout.write("Another scheduler is still running (deploy overlap); waiting for it to stop.")
                waited = True
            time.sleep(15)

    def handle(self, *args, once=False, **opts):
        skip = {s.strip() for s in os.environ.get("NETPILOT_SCHEDULER_SKIP", "").split(",") if s.strip()}
        jobs = {name: spec for name, spec in settings.CELERY_BEAT_SCHEDULE.items() if name not in skip}
        next_run = {name: 0.0 for name in jobs}
        book = JobBook(jobs)
        # SQLite allows one writer at a time: run jobs one by one there; side by side on PostgreSQL.
        sqlite = "sqlite" in settings.DATABASES["default"]["ENGINE"]
        workers = 1 if (sqlite or once) else int(os.environ.get("NETPILOT_SCHEDULER_WORKERS", "4"))
        if not sqlite and not once:
            self._hold_single_runner_lock()
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="np-job")
        self.stdout.write(f"Scheduler running {len(jobs)} jobs ({workers} at a time): {', '.join(sorted(jobs))}")
        last_beat = 0.0
        futures = []
        while True:
            now = time.monotonic()
            if now - last_beat >= 60:  # "I'm alive" + job report: checked by the dashboard and the go-live page
                try:
                    from apps.core.models import SystemSetting
                    from apps.core.operations import heartbeat

                    close_old_connections()
                    heartbeat()
                    SystemSetting.objects.update_or_create(key="scheduler.jobs", defaults={"value": book.snapshot(),
                                                                                          "category": "general"})
                    last_beat = now
                except Exception:  # noqa: BLE001
                    log.exception("Scheduler heartbeat failed")
            for name, spec in jobs.items():
                if now < next_run[name]:
                    continue
                interval = float(getattr(spec["schedule"], "total_seconds", lambda: spec["schedule"])())
                next_run[name] = now + interval
                with book.lock:
                    if book.jobs[name]["running"]:
                        continue  # still busy from last time: never run the same job twice at once
                    book.jobs[name]["running"] = True
                futures.append(pool.submit(_run_job, name, spec, interval, book))
            if once:
                for f in futures:
                    f.result()
                pool.shutdown()
                return
            futures = [f for f in futures if not f.done()]
            time.sleep(2)

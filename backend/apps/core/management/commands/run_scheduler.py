"""Run NetPilot's periodic jobs without Celery beat / a broker (single-container hosts such as Render's free plan).

    python manage.py run_scheduler            # loop forever
    python manage.py run_scheduler --once     # run everything due once (useful in cron)

Uses the same schedule as Celery beat (settings.CELERY_BEAT_SCHEDULE). Each job runs in-process with its own error
handling, so one failing job never stops the others. Set NETPILOT_SCHEDULER_SKIP to a comma-separated list of
schedule names to leave out (e.g. "poll-routers,poll-starlink" on a very small server).
"""
import importlib
import logging
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

log = logging.getLogger("netpilot.scheduler")


class Command(BaseCommand):
    help = "Run periodic jobs in-process (for hosts without a Celery worker)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, once=False, **opts):
        skip = {s.strip() for s in os.environ.get("NETPILOT_SCHEDULER_SKIP", "").split(",") if s.strip()}
        jobs = {name: spec for name, spec in settings.CELERY_BEAT_SCHEDULE.items() if name not in skip}
        next_run = {name: 0.0 for name in jobs}
        self.stdout.write(f"Scheduler running {len(jobs)} jobs: {', '.join(sorted(jobs))}")
        last_beat = 0.0
        while True:
            now = time.monotonic()
            if now - last_beat >= 60:  # "I'm alive": checked by the dashboard and the go-live checklist
                try:
                    from apps.core.operations import heartbeat

                    close_old_connections()
                    heartbeat()
                    last_beat = now
                except Exception:  # noqa: BLE001
                    log.exception("Scheduler heartbeat failed")
            for name, spec in jobs.items():
                if now < next_run[name]:
                    continue
                interval = float(getattr(spec["schedule"], "total_seconds", lambda: spec["schedule"])())
                next_run[name] = now + interval
                module, _, func = spec["task"].rpartition(".")
                try:
                    close_old_connections()
                    task = getattr(importlib.import_module(module), func)
                    (task.run if hasattr(task, "run") else task)()
                except Exception:  # noqa: BLE001 - keep the other jobs running
                    log.exception("Scheduled job %s failed", name)
                finally:
                    close_old_connections()
            if once:
                return
            time.sleep(5)

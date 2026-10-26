from __future__ import annotations

import threading

from seminar_notify.models import RunReport
from seminar_notify.scheduler import SeminarScheduler


class Service:
    def __init__(self) -> None:
        self.started = threading.Event()

    def startup(self):
        self.started.set()
        return RunReport(mode="startup")

    def run_once(self):
        return RunReport(mode="run-once")


def test_scheduler_registers_both_shanghai_cron_jobs(app_config):
    service = Service()
    scheduler = SeminarScheduler(app_config, service)  # type: ignore[arg-type]
    scheduler.start()
    try:
        assert service.started.wait(timeout=2)
        jobs = scheduler.scheduler.get_jobs()
        assert len(jobs) == 2
        assert {job.id for job in jobs} == {"seminar-10:00", "seminar-22:00"}
        assert all(str(job.trigger.timezone) == "Asia/Shanghai" for job in jobs)
    finally:
        scheduler.shutdown()

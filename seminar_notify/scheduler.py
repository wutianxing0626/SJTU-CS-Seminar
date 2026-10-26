from __future__ import annotations

import logging
import threading

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .config import AppConfig
from .service import SeminarService


logger = logging.getLogger(__name__)


class SeminarScheduler:
    def __init__(self, config: AppConfig, service: SeminarService) -> None:
        self.config = config
        self.service = service
        self.scheduler = BackgroundScheduler(timezone=config.timezone_info, daemon=True)

    def start(self) -> None:
        for value in self.config.schedule_times:
            hour, minute = (int(part) for part in value.split(":"))
            self.scheduler.add_job(
                self._scheduled_run,
                CronTrigger(
                    hour=hour,
                    minute=minute,
                    timezone=self.config.timezone_info,
                ),
                id=f"seminar-{value}",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=300,
            )
        self.scheduler.start()
        threading.Thread(
            target=self._startup_run, name="startup-scan", daemon=True
        ).start()

    def _scheduled_run(self) -> None:
        try:
            report = self.service.run_once()
            logger.info("定时扫描完成: %s", report.as_dict())
        except Exception:
            logger.exception("定时扫描失败")

    def _startup_run(self) -> None:
        try:
            report = self.service.startup()
            logger.info("启动扫描完成: %s", report.as_dict())
        except Exception:
            logger.exception("启动扫描失败")

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    @property
    def running(self) -> bool:
        return self.scheduler.running

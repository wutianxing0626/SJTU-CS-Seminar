from __future__ import annotations

import atexit
import json
import logging
from pathlib import Path

from flask import Flask, jsonify

from .config import AppConfig, load_config
from .notifier import NotifierError
from .runtime import LockBusy
from .scheduler import SeminarScheduler
from .service import SeminarService


logger = logging.getLogger(__name__)


def create_app(
    config: AppConfig | None = None,
    service: SeminarService | None = None,
    start_scheduler: bool = True,
) -> Flask:
    config = config or load_config()
    service = service or SeminarService(config)
    app = Flask(__name__)
    app.config["SEMINAR_SERVICE"] = service
    scheduler: SeminarScheduler | None = None
    if start_scheduler:
        scheduler = SeminarScheduler(config, service)
        scheduler.start()
        app.config["SEMINAR_SCHEDULER"] = scheduler
        atexit.register(scheduler.shutdown)

    @app.get("/healthz")
    def healthz():
        try:
            database_ok = service.storage.healthcheck()
            last_run_raw = service.storage.get_meta("last_run") if database_ok else None
            baseline_ready = service.storage.has_baseline() if database_ok else False
        except Exception:
            logger.exception("数据库健康检查失败")
            database_ok = False
            last_run_raw = None
            baseline_ready = False
        try:
            last_run = json.loads(last_run_raw) if last_run_raw else None
        except json.JSONDecodeError:
            last_run = None
        status = "ok" if database_ok else "error"
        return (
            jsonify(
                {
                    "status": status,
                    "timezone": config.timezone,
                    "schedule_times": list(config.schedule_times),
                    "scheduler_running": bool(scheduler and scheduler.running),
                    "baseline_ready": baseline_ready,
                    "last_run": last_run,
                }
            ),
            200 if database_ok else 503,
        )

    @app.post("/run-once")
    def run_once():
        try:
            report = service.run_once()
        except LockBusy as exc:
            return jsonify({"status": "busy", "message": str(exc)}), 409
        except Exception as exc:
            logger.exception("手动扫描失败")
            return jsonify({"status": "error", "message": str(exc)}), 500
        return jsonify(report.as_dict())

    @app.post("/send-test")
    def send_test():
        try:
            service.send_test()
        except NotifierError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 502
        return jsonify({"status": "sent"})

    return app


def setup_logging(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if any(getattr(handler, "_seminar_handler", False) for handler in root.handlers):
        return
    from logging.handlers import RotatingFileHandler

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    stream._seminar_handler = True  # type: ignore[attr-defined]
    root.addHandler(stream)
    file_handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler._seminar_handler = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)

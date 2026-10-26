from __future__ import annotations

import logging
import os

from seminar_notify.config import load_config
from seminar_notify.web import create_app, setup_logging


config = load_config()
setup_logging(config.log_path)
logging.getLogger(__name__).info(
    "启动讲座通知器，计划时间：%s（%s）",
    ",".join(config.schedule_times),
    config.timezone,
)

app = create_app(
    config=config,
    start_scheduler=os.getenv("SEMINAR_DISABLE_SCHEDULER", "0") != "1",
)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=False, use_reloader=False)

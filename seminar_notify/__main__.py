from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .config import ConfigError, load_config
from .notifier import NotifierError
from .runtime import LockBusy
from .service import SeminarService
from .web import setup_logging


logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="上海交大讲座通知器")
    parser.add_argument(
        "mode", choices=("dry-run", "run-once", "test-webhook", "bootstrap")
    )
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        setup_logging(config.log_path)
        service = SeminarService(config, initialize_storage=args.mode != "dry-run")
        if args.mode == "dry-run":
            report = service.dry_run()
            print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
            return 1 if report.errors else 0
        if args.mode == "test-webhook":
            service.send_test()
            print(json.dumps({"status": "sent"}, ensure_ascii=False))
            return 0
        if args.mode == "bootstrap":
            report = service.bootstrap()
        else:
            report = service.run_once()
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        return 1 if report.errors else 0
    except (ConfigError, LockBusy, NotifierError) as exc:
        logger.error("%s", exc)
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1
    except Exception as exc:
        logger.exception("命令执行失败")
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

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

QUERY_MODES = {"latest", "upcoming", "today", "sources-status"}
TEST_MESSAGE_KINDS = ("summary", "alert", "query")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="上海交大讲座通知器")
    parser.add_argument(
        "mode",
        choices=(
            "dry-run",
            "run-once",
            "test-webhook",
            "test-message",
            "bootstrap",
            *sorted(QUERY_MODES),
        ),
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--kind", choices=TEST_MESSAGE_KINDS)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit 必须大于 0")
    if args.days < 1:
        parser.error("--days 必须大于 0")
    if args.preview and args.mode not in QUERY_MODES:
        parser.error("--preview 只能用于查询命令")
    if args.mode == "test-message" and args.kind is None:
        parser.error("test-message 必须指定 --kind")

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
        if args.mode == "test-message":
            service.send_style_test(args.kind)
            print(json.dumps({"status": "sent", "kind": args.kind}, ensure_ascii=False))
            return 0
        if args.mode in QUERY_MODES:
            if args.mode == "latest":
                messages = service.latest_query_messages(args.limit)
            elif args.mode == "upcoming":
                messages = service.upcoming_query_messages(args.days)
            elif args.mode == "today":
                messages = service.today_query_messages()
            else:
                messages = service.source_status_messages()
            if not args.preview:
                service.send_query_messages(f"query-{args.mode}", messages)
            print("\n\n---\n\n".join(message.text for message in messages))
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

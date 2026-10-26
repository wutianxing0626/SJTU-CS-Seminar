from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, time
from typing import Callable, Protocol

from .config import AppConfig, SourceConfig
from .models import EventRecord, RunReport, SourceFetchResult
from .notifier import FeishuNotifier
from .runtime import RunLock
from .sources import SourceFetcher
from .storage import SourceState, Storage, utc_now


logger = logging.getLogger(__name__)


class Fetcher(Protocol):
    def fetch(self, source: SourceConfig) -> SourceFetchResult: ...


class Notifier(Protocol):
    def send_text(self, text: str) -> None: ...


@dataclass
class MessageChunk:
    text: str
    event_ids: list[int]


class SeminarService:
    def __init__(
        self,
        config: AppConfig,
        storage: Storage | None = None,
        fetcher: Fetcher | None = None,
        notifier: Notifier | None = None,
        now: Callable[[], datetime] | None = None,
        initialize_storage: bool = True,
    ) -> None:
        self.config = config
        self.storage = storage or Storage(
            config.database_path, config.title_similarity_threshold
        )
        if initialize_storage:
            self.storage.initialize()
        self.fetcher = fetcher or SourceFetcher(config)
        self.notifier = notifier or FeishuNotifier(
            config.webhook_url,
            retries=config.request.retries,
            timeout_seconds=config.request.timeout_seconds,
        )
        self.now = now or (lambda: datetime.now(config.timezone_info))
        self.run_lock = RunLock(config.database_path.parent / "run.lock")

    def startup(self) -> RunReport:
        with self.run_lock:
            if self.storage.has_baseline():
                return self._run_once_locked("startup")
            return self._bootstrap_locked()

    def bootstrap(self) -> RunReport:
        with self.run_lock:
            return self._bootstrap_locked()

    def run_once(self) -> RunReport:
        with self.run_lock:
            if not self.storage.has_baseline():
                return self._bootstrap_locked()
            return self._run_once_locked("run-once")

    def dry_run(self) -> RunReport:
        with self.run_lock:
            return self._dry_run_locked()

    def send_test(self) -> None:
        self.notifier.send_text("【上海交大讲座通知】飞书 Webhook 测试成功。")

    def _dry_run_locked(self) -> RunReport:
        results = self._fetch_all()
        report = RunReport(mode="dry-run")
        report.sources = self._source_report(results)
        report.errors = [
            f"{result.source_name}: {result.error}"
            for result in results
            if result.error
        ]
        return report

    def _bootstrap_locked(self) -> RunReport:
        if self.storage.has_baseline():
            return RunReport(mode="bootstrap")

        results = self._fetch_all()
        report = RunReport(mode="bootstrap")
        report.sources = self._source_report(results)
        failures = [result for result in results if not result.ok]
        if failures:
            report.errors = [
                f"{result.source_name}: {result.error}" for result in failures
            ]
            self._update_source_health(results)
            self._maybe_send_health_message(results, report)
            self._save_last_run(report)
            return report

        for result in results:
            self.storage.ingest_items(result.items, baseline=True)
        self.storage.mark_baseline()
        self._update_source_health(results)
        report.baseline_created = True
        self._save_last_run(report, successful=True)
        return report

    def _run_once_locked(self, mode: str) -> RunReport:
        results = self._fetch_all()
        report = RunReport(mode=mode)
        report.sources = self._source_report(results)

        for result in results:
            if result.ok:
                ingested = self.storage.ingest_items(result.items, baseline=False)
                if ingested.new_event_ids:
                    logger.info(
                        "来源 %s 发现 %s 个新事件",
                        result.source_name,
                        len(ingested.new_event_ids),
                    )
            else:
                report.errors.append(f"{result.source_name}: {result.error}")

        pending = self.storage.pending_events()
        report.new_events = len(pending)
        current = self.now()
        expired = [event for event in pending if self._is_expired(event, current)]
        deliverable = [event for event in pending if event not in expired]
        self.storage.suppress_events([event.id for event in expired])
        report.suppressed_events = len(expired)

        sent_event_ids: set[int] = set()
        failed_event_ids: set[int] = set()
        for chunk in self.build_event_messages(deliverable):
            if self._send_and_record("event-summary", chunk.text, chunk.event_ids):
                sent_event_ids.update(chunk.event_ids)
                report.messages_sent += 1
            else:
                failed_event_ids.update(chunk.event_ids)
                report.errors.append("新增讲座飞书通知发送失败，事件保留为待通知")
        self.storage.mark_events_notified(list(sent_event_ids - failed_event_ids))

        self._update_source_health(results)
        report.alerts_sent = self._maybe_send_health_message(results, report)
        self._save_last_run(report, successful=any(result.ok for result in results))
        return report

    def _fetch_all(self) -> list[SourceFetchResult]:
        return [self.fetcher.fetch(source) for source in self.config.sources]

    def _source_report(
        self, results: list[SourceFetchResult]
    ) -> list[dict[str, object]]:
        return [
            {
                "id": result.source_id,
                "name": result.source_name,
                "ok": result.ok,
                "page_count": result.page_count,
                "fetched_pages": result.fetched_pages,
                "entries": len(result.items),
                "error": result.error,
            }
            for result in results
        ]

    def _update_source_health(
        self,
        results: list[SourceFetchResult],
    ) -> tuple[dict[str, SourceState], dict[str, SourceState]]:
        previous: dict[str, SourceState] = {}
        current: dict[str, SourceState] = {}
        for result in results:
            previous[result.source_id] = self.storage.source_state(result.source_id)
            if result.ok:
                current[result.source_id] = self.storage.record_source_success(
                    result.source_id
                )
            else:
                current[result.source_id] = self.storage.record_source_failure(
                    result.source_id, result.error or "未知错误"
                )
        return previous, current

    def _maybe_send_health_message(
        self, results: list[SourceFetchResult], report: RunReport
    ) -> bool:
        deltas = self._health_deltas(results)
        if not deltas["errors"] and not deltas["recoveries"]:
            return False
        heading = "【讲座通知异常】" if deltas["errors"] else "【讲座通知恢复】"
        if deltas["errors"] and deltas["recoveries"]:
            heading = "【讲座通知状态变化】"
        text = heading + "\n" + "\n".join(deltas["errors"] + deltas["recoveries"])
        if not self._send_and_record("health-alert", text, []):
            report.errors.append("来源异常或恢复提醒发送失败")
            return False

        for source_id in deltas["error_source_ids"]:
            self.storage.set_source_alert(source_id, True)
        for source_id in deltas["recovery_source_ids"]:
            self.storage.set_source_alert(source_id, False)
        if deltas["set_global_alert"]:
            self.storage.set_meta("global_alert_active", "1")
        if deltas["clear_global_alert"]:
            self.storage.set_meta("global_alert_active", None)
        return True

    def _health_deltas(self, results: list[SourceFetchResult]) -> dict[str, object]:
        errors: list[str] = []
        recoveries: list[str] = []
        error_source_ids: list[str] = []
        recovery_source_ids: list[str] = []
        all_failed = bool(results) and not any(result.ok for result in results)
        global_alert = self.storage.get_meta("global_alert_active") == "1"
        for result in results:
            state = self.storage.source_state(result.source_id)
            if result.ok:
                if state.alert_active:
                    recoveries.append(f"{result.source_name}：连接已恢复。")
                    recovery_source_ids.append(result.source_id)
            elif state.consecutive_failures >= 2 and not state.alert_active:
                errors.append(
                    f"{result.source_name}：已连续 {state.consecutive_failures} 轮抓取失败。{result.error}"
                )
                error_source_ids.append(result.source_id)
        if all_failed and not global_alert:
            if not errors:
                names = "、".join(result.source_name for result in results)
                errors.append(f"本轮全部信源失败：{names}。")
            error_source_ids.extend(
                result.source_id
                for result in results
                if result.source_id not in error_source_ids
            )
        clear_global_alert = global_alert and not all_failed
        if clear_global_alert:
            recoveries.append("至少一个信源已恢复。")
        return {
            "errors": errors,
            "recoveries": recoveries,
            "error_source_ids": error_source_ids,
            "recovery_source_ids": recovery_source_ids,
            "set_global_alert": all_failed and not global_alert,
            "clear_global_alert": clear_global_alert,
        }

    def _send_and_record(self, kind: str, text: str, event_ids: list[int]) -> bool:
        try:
            self.notifier.send_text(text)
            self.storage.record_notification(kind, "sent", event_ids, text)
            return True
        except Exception as exc:
            logger.exception("发送 %s 失败", kind)
            self.storage.record_notification(kind, "failed", event_ids, text, str(exc))
            return False

    def build_event_messages(self, events: list[EventRecord]) -> list[MessageChunk]:
        if not events:
            return []
        blocks = [self._format_event(event) for event in events]
        max_chars = self.config.max_message_chars
        single = self._compose_event_message(blocks, len(events))
        if len(single) <= max_chars:
            return [MessageChunk(single, [event.id for event in events])]

        raw_chunks: list[MessageChunk] = []
        current_blocks: list[str] = []
        current_ids: list[int] = []
        for event, block in zip(events, blocks):
            candidate = self._compose_event_message(
                current_blocks + [block], len(current_blocks) + 1
            )
            if current_blocks and len(candidate) > max_chars:
                raw_chunks.append(
                    MessageChunk(
                        "\n\n".join(current_blocks),
                        current_ids,
                    )
                )
                current_blocks = []
                current_ids = []
            current_blocks.append(block)
            current_ids.append(event.id)
        if current_blocks:
            raw_chunks.append(MessageChunk("\n\n".join(current_blocks), current_ids))

        chunks: list[MessageChunk] = []
        if all(
            len(f"【新增讲座摘要 {index}/{len(raw_chunks)}】\n" + chunk.text)
            <= max_chars
            for index, chunk in enumerate(raw_chunks, start=1)
        ):
            for index, chunk in enumerate(raw_chunks, start=1):
                prefix = f"【新增讲座摘要 {index}/{len(raw_chunks)}】\n"
                chunks.append(MessageChunk(prefix + chunk.text, chunk.event_ids))
            return chunks

        split_bodies: list[MessageChunk] = []
        for chunk in raw_chunks:
            logger.warning("讲座摘要超过飞书长度限制，将明确分片发送")
            available = max(1, max_chars - 40)
            for position in range(0, len(chunk.text), available):
                split_bodies.append(
                    MessageChunk(
                        chunk.text[position : position + available], chunk.event_ids
                    )
                )
        for index, chunk in enumerate(split_bodies, start=1):
            prefix = f"【新增讲座摘要 {index}/{len(split_bodies)}】\n"
            chunks.append(MessageChunk(prefix + chunk.text, chunk.event_ids))
        return chunks

    @staticmethod
    def _compose_event_message(
        blocks: list[str],
        count: int,
    ) -> str:
        title = "【新增讲座摘要】"
        return f"{title}\n本轮 {count} 场\n\n" + "\n\n".join(blocks)

    @staticmethod
    def _format_event(event: EventRecord) -> str:
        sources = "、".join(
            dict.fromkeys(source["source_name"] for source in event.sources)
        )
        links = list(dict.fromkeys(source["url"] for source in event.sources))
        lines = [event.title, f"来源：{sources or '未知'}"]
        display_time = event.display_time
        location = event.location
        speaker = event.speaker
        host = event.host
        if event.sources:
            display_time = display_time or _source_display_time(event.sources[0])
            location = location or str(event.sources[0].get("location") or "")
            speaker = speaker or str(event.sources[0].get("speaker") or "")
            host = host or str(event.sources[0].get("host") or "")
        if display_time:
            lines.append(f"时间：{display_time}")
        if location:
            lines.append(f"地点：{location}")
        if speaker:
            lines.append(f"主讲人：{speaker}")
        if host:
            lines.append(f"主持人：{host}")
        lines.extend(f"详情：{link}" for link in links)
        return "\n".join(lines)

    @staticmethod
    def _is_expired(event: EventRecord, current: datetime) -> bool:
        if event.event_date is None:
            return False
        end_date = event.end_date or event.event_date
        if event.end_time:
            hour, minute = _clock(event.end_time)
        elif event.end_date and event.end_date != event.event_date:
            hour, minute = (23, 59)
        elif event.start_time:
            hour, minute = _clock(event.start_time)
        else:
            hour, minute = (23, 59)
        end_at = datetime.combine(end_date, time(hour, minute), tzinfo=current.tzinfo)
        return end_at < current

    def _save_last_run(self, report: RunReport, successful: bool = False) -> None:
        payload = report.as_dict()
        payload["at"] = utc_now()
        self.storage.set_meta("last_run", json.dumps(payload, ensure_ascii=False))
        if successful:
            self.storage.set_meta("last_successful_scan_at", utc_now())


def _clock(value: str) -> tuple[int, int]:
    hour, minute = value.split(":", maxsplit=1)
    return int(hour), int(minute)


def _source_display_time(source: dict[str, object]) -> str:
    event_date = source.get("event_date")
    start_time = source.get("start_time")
    if not event_date:
        return ""
    return " ".join(str(value) for value in (event_date, start_time) if value)

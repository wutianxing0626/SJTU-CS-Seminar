from __future__ import annotations

from collections import deque
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from seminar_notify.config import load_config
from seminar_notify.models import SourceFetchResult, SourceItem


FIXTURES = Path(__file__).parent / "fixtures"


class FixtureClient:
    def __init__(self, mapping: dict[str, str]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    def get_text(self, url: str) -> str:
        self.calls.append(url)
        return self.mapping[url]


class ScriptedFetcher:
    def __init__(self, source_ids: list[str]) -> None:
        self.queues = {source_id: deque() for source_id in source_ids}
        self.defaults: dict[str, SourceFetchResult] = {}

    def add(
        self,
        source_id: str,
        source_name: str,
        items: list[SourceItem] | None = None,
        error: str | None = None,
    ) -> None:
        self.queues[source_id].append(
            SourceFetchResult(
                source_id=source_id,
                source_name=source_name,
                items=items or [],
                page_count=1,
                fetched_pages=1,
                error=error,
            )
        )

    def fetch(self, source):
        queue = self.queues[source.id]
        if queue:
            self.defaults[source.id] = queue.popleft()
        return self.defaults[source.id]


class FakeNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.failures = 0
        self.fail_on_attempts: set[int] = set()
        self.attempts = 0

    def send_text(self, text: str) -> None:
        self.attempts += 1
        if self.failures:
            self.failures -= 1
            raise RuntimeError("webhook failed")
        if self.attempts in self.fail_on_attempts:
            raise RuntimeError("webhook failed")
        self.messages.append(text)


@pytest.fixture
def app_config(tmp_path):
    config = load_config(Path("config.json"))
    legacy_sources = tuple(
        source for source in config.sources if source.id in {"cs", "soai"}
    )
    return replace(
        config,
        sources=legacy_sources,
        database_path=tmp_path / "seminars.db",
        log_path=tmp_path / "seminar-notify.log",
        webhook_url="https://example.invalid/hook",
        alert_mention_open_id="ou_test_user",
    )


def make_item(
    source_id: str,
    source_name: str,
    title: str,
    event_date: date | None = date(2026, 11, 20),
    start_time: str | None = "14:00",
    url_id: str = "1",
    location: str = "人工智能学院",
    speaker: str = "测试讲者",
    host: str = "测试主持人",
    abstract: str = "",
) -> SourceItem:
    display = event_date.isoformat() if event_date else ""
    if start_time:
        display = f"{display} {start_time}"
    domains = {
        "cs": "cs.sjtu.edu.cn/xshd",
        "soai": "soai.sjtu.edu.cn/cn/academicdetails/xshd",
        "jhc": "jhc.sjtu.edu.cn/seminar",
    }
    return SourceItem(
        source_id=source_id,
        source_name=source_name,
        url=f"https://{domains[source_id]}/{url_id}",
        title=title,
        event_date=event_date,
        start_time=start_time,
        display_time=display,
        location=location,
        speaker=speaker,
        host=host if source_id == "soai" else "",
        abstract=abstract,
    )


class FixedClock:
    def __init__(self, value: str = "2026-10-26T09:00:00") -> None:
        self.value = datetime.fromisoformat(value).replace(
            tzinfo=ZoneInfo("Asia/Shanghai")
        )

    def __call__(self) -> datetime:
        return self.value

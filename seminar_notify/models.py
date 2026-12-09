from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class SourceItem:
    source_id: str
    source_name: str
    url: str
    title: str
    event_date: date | None = None
    start_time: str | None = None
    end_date: date | None = None
    end_time: str | None = None
    display_time: str = ""
    location: str = ""
    speaker: str = ""
    host: str = ""
    abstract: str = ""

    def sort_key(self) -> tuple[datetime, str]:
        if self.event_date is None:
            return (datetime.max, self.title)
        hour, minute = _clock_parts(self.start_time)
        return (
            datetime.combine(self.event_date, datetime.min.time()).replace(
                hour=hour, minute=minute
            ),
            self.title,
        )


@dataclass
class SourceFetchResult:
    source_id: str
    source_name: str
    items: list[SourceItem]
    page_count: int
    fetched_pages: int
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass
class EventRecord:
    id: int
    title: str
    normalized_title: str
    event_date: date | None
    start_time: str | None
    end_date: date | None
    end_time: str | None
    display_time: str
    location: str
    speaker: str
    host: str
    abstract: str
    status: str
    pending_kind: str | None = None
    pending_change_fields: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RunReport:
    mode: str
    baseline_created: bool = False
    new_events: int = 0
    updated_events: int = 0
    suppressed_events: int = 0
    messages_sent: int = 0
    alerts_sent: bool = False
    sources: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "baseline_created": self.baseline_created,
            "new_events": self.new_events,
            "updated_events": self.updated_events,
            "suppressed_events": self.suppressed_events,
            "messages_sent": self.messages_sent,
            "alerts_sent": self.alerts_sent,
            "sources": self.sources,
            "errors": self.errors,
        }


def _clock_parts(value: str | None) -> tuple[int, int]:
    if not value:
        return (0, 0)
    try:
        hour, minute = value.split(":", maxsplit=1)
        return (int(hour), int(minute))
    except (TypeError, ValueError):
        return (0, 0)

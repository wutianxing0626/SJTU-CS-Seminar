from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterator

from .models import EventRecord, SourceItem
from .sources import normalize_title


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    event_date TEXT,
    start_time TEXT,
    end_date TEXT,
    end_time TEXT,
    display_time TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    speaker TEXT NOT NULL DEFAULT '',
    host TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'notified', 'baseline', 'suppressed')),
    created_at TEXT NOT NULL,
    notified_at TEXT,
    suppressed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_match
    ON events(event_date, start_time, normalized_title);
CREATE TABLE IF NOT EXISTS source_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    event_date TEXT,
    start_time TEXT,
    end_date TEXT,
    end_time TEXT,
    display_time TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    speaker TEXT NOT NULL DEFAULT '',
    host TEXT NOT NULL DEFAULT '',
    event_id INTEGER REFERENCES events(id),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE(source_id, url)
);
CREATE TABLE IF NOT EXISTS source_state (
    source_id TEXT PRIMARY KEY,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    alert_active INTEGER NOT NULL DEFAULT 0,
    last_success_at TEXT,
    last_attempt_at TEXT,
    last_error TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    event_ids TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    sent_at TEXT,
    error TEXT
);
"""


@dataclass
class IngestResult:
    new_items: int
    updated_items: int
    new_event_ids: list[int]


@dataclass
class SourceState:
    source_id: str
    consecutive_failures: int
    alert_active: bool
    last_success_at: str | None
    last_attempt_at: str | None
    last_error: str | None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: str | Path, similarity_threshold: float = 0.9) -> None:
        self.path = Path(path)
        self.similarity_threshold = similarity_threshold

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def healthcheck(self) -> bool:
        with self.connect() as db:
            return db.execute("SELECT 1").fetchone()[0] == 1

    def get_meta(self, key: str) -> str | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE key = ?", (key,)
            ).fetchone()
            return str(row["value"]) if row else None

    def set_meta(self, key: str, value: str | None) -> None:
        with self.connect() as db:
            if value is None:
                db.execute("DELETE FROM metadata WHERE key = ?", (key,))
            else:
                db.execute(
                    "INSERT INTO metadata(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )

    def has_baseline(self) -> bool:
        return self.get_meta("baseline_at") is not None

    def mark_baseline(self) -> None:
        self.set_meta("baseline_at", utc_now())

    def ingest_items(
        self, items: list[SourceItem], baseline: bool = False
    ) -> IngestResult:
        now = utc_now()
        status = "baseline" if baseline else "pending"
        new_items = 0
        updated_items = 0
        new_event_ids: list[int] = []

        with self.connect() as db:
            for item in items:
                normalized = normalize_title(item.title)
                existing = db.execute(
                    "SELECT id, event_id FROM source_items WHERE source_id = ? AND url = ?",
                    (item.source_id, item.url),
                ).fetchone()
                if existing:
                    db.execute(
                        """
                        UPDATE source_items SET
                            source_name = ?, title = ?, normalized_title = ?,
                            event_date = ?, start_time = ?, end_date = ?, end_time = ?,
                            display_time = ?, location = ?, speaker = ?, host = ?,
                            last_seen_at = ?
                        WHERE id = ?
                        """,
                        (
                            item.source_name,
                            item.title,
                            normalized,
                            _iso_date(item.event_date),
                            item.start_time,
                            _iso_date(item.end_date),
                            item.end_time,
                            item.display_time,
                            item.location,
                            item.speaker,
                            item.host,
                            now,
                            existing["id"],
                        ),
                    )
                    if existing["event_id"] is None:
                        event_id = self._find_or_create_event(
                            db, item, normalized, status, now
                        )
                        db.execute(
                            "UPDATE source_items SET event_id = ? WHERE id = ?",
                            (event_id, existing["id"]),
                        )
                    updated_items += 1
                    continue

                event_id, created = self._find_or_create_event(
                    db, item, normalized, status, now
                )
                db.execute(
                    """
                    INSERT INTO source_items(
                        source_id, source_name, url, title, normalized_title,
                        event_date, start_time, end_date, end_time, display_time,
                        location, speaker, host, event_id, first_seen_at, last_seen_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.source_id,
                        item.source_name,
                        item.url,
                        item.title,
                        normalized,
                        _iso_date(item.event_date),
                        item.start_time,
                        _iso_date(item.end_date),
                        item.end_time,
                        item.display_time,
                        item.location,
                        item.speaker,
                        item.host,
                        event_id,
                        now,
                        now,
                    ),
                )
                new_items += 1
                if created:
                    new_event_ids.append(event_id)

        return IngestResult(
            new_items=new_items,
            updated_items=updated_items,
            new_event_ids=new_event_ids,
        )

    def _find_or_create_event(
        self,
        db: sqlite3.Connection,
        item: SourceItem,
        normalized: str,
        status: str,
        now: str,
    ) -> tuple[int, bool]:
        if item.event_date is not None:
            rows = db.execute(
                """
                SELECT id, normalized_title, title, start_time, event_date
                FROM events
                WHERE event_date = ? AND (
                    start_time = ? OR (start_time IS NULL AND ? IS NULL)
                )
                ORDER BY id
                """,
                (_iso_date(item.event_date), item.start_time, item.start_time),
            ).fetchall()
            for row in rows:
                ratio = SequenceMatcher(
                    None, normalized, str(row["normalized_title"])
                ).ratio()
                if (
                    normalized == row["normalized_title"]
                    or ratio >= self.similarity_threshold
                ):
                    return int(row["id"]), False

        cursor = db.execute(
            """
            INSERT INTO events(
                title, normalized_title, event_date, start_time, end_date,
                end_time, display_time, location, speaker, host, status, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.title,
                normalized,
                _iso_date(item.event_date),
                item.start_time,
                _iso_date(item.end_date),
                item.end_time,
                item.display_time,
                item.location,
                item.speaker,
                item.host,
                status,
                now,
            ),
        )
        return int(cursor.lastrowid), True

    def pending_events(self) -> list[EventRecord]:
        with self.connect() as db:
            event_rows = db.execute(
                """
                SELECT id, title, normalized_title, event_date, start_time,
                       end_date, end_time, display_time, location, speaker, host, status
                FROM events WHERE status = 'pending' ORDER BY event_date, start_time, id
                """
            ).fetchall()
            events: list[EventRecord] = []
            for row in event_rows:
                source_rows = db.execute(
                    """
                    SELECT source_id, source_name, url, title, display_time,
                           event_date, start_time, speaker, host, location
                    FROM source_items WHERE event_id = ? ORDER BY source_id, id
                    """,
                    (row["id"],),
                ).fetchall()
                event = _event_from_row(row)
                event.sources = [dict(source) for source in source_rows]
                events.append(event)
            return events

    def all_events(self) -> list[EventRecord]:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT id, title, normalized_title, event_date, start_time,
                       end_date, end_time, display_time, location, speaker, host, status
                FROM events ORDER BY id
                """
            ).fetchall()
            return [_event_from_row(row) for row in rows]

    def latest_events(self, limit: int) -> list[EventRecord]:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT id, title, normalized_title, event_date, start_time,
                       end_date, end_time, display_time, location, speaker, host, status
                FROM events
                ORDER BY (event_date IS NULL), event_date DESC,
                         (start_time IS NULL), start_time DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [self._event_with_sources(db, row) for row in rows]

    def query_events(self) -> list[EventRecord]:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT id, title, normalized_title, event_date, start_time,
                       end_date, end_time, display_time, location, speaker, host, status
                FROM events
                ORDER BY (event_date IS NULL), event_date, start_time, id
                """
            ).fetchall()
            return [self._event_with_sources(db, row) for row in rows]

    @staticmethod
    def _event_with_sources(db: sqlite3.Connection, row: sqlite3.Row) -> EventRecord:
        source_rows = db.execute(
            """
            SELECT source_id, source_name, url, title, display_time,
                   event_date, start_time, speaker, host, location
            FROM source_items WHERE event_id = ? ORDER BY source_id, id
            """,
            (row["id"],),
        ).fetchall()
        event = _event_from_row(row)
        event.sources = [dict(source) for source in source_rows]
        return event

    def mark_events_notified(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        now = utc_now()
        placeholders = ",".join("?" for _ in event_ids)
        with self.connect() as db:
            db.execute(
                f"UPDATE events SET status = 'notified', notified_at = ? "
                f"WHERE id IN ({placeholders}) AND status = 'pending'",
                (now, *event_ids),
            )

    def suppress_events(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        now = utc_now()
        placeholders = ",".join("?" for _ in event_ids)
        with self.connect() as db:
            db.execute(
                f"UPDATE events SET status = 'suppressed', suppressed_at = ? "
                f"WHERE id IN ({placeholders}) AND status = 'pending'",
                (now, *event_ids),
            )

    def record_notification(
        self,
        kind: str,
        status: str,
        event_ids: list[int],
        message: str,
        error: str | None = None,
    ) -> None:
        attempted_at = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO notifications(kind, status, event_ids, message, attempted_at, sent_at, error)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kind,
                    status,
                    json.dumps(event_ids),
                    message,
                    attempted_at,
                    attempted_at if status == "sent" else None,
                    error,
                ),
            )

    def source_state(self, source_id: str) -> SourceState:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM source_state WHERE source_id = ?", (source_id,)
            ).fetchone()
        if row is None:
            return SourceState(source_id, 0, False, None, None, None)
        return _source_state_from_row(row)

    def record_source_success(self, source_id: str) -> SourceState:
        now = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO source_state(
                    source_id, consecutive_failures, alert_active, last_success_at,
                    last_attempt_at, last_error
                ) VALUES(?, 0, 0, ?, ?, NULL)
                ON CONFLICT(source_id) DO UPDATE SET
                    consecutive_failures = 0,
                    last_success_at = excluded.last_success_at,
                    last_attempt_at = excluded.last_attempt_at,
                    last_error = NULL
                """,
                (source_id, now, now),
            )
        return self.source_state(source_id)

    def record_source_failure(self, source_id: str, error: str) -> SourceState:
        now = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO source_state(
                    source_id, consecutive_failures, alert_active, last_attempt_at, last_error
                ) VALUES(?, 1, 0, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    consecutive_failures = source_state.consecutive_failures + 1,
                    last_attempt_at = excluded.last_attempt_at,
                    last_error = excluded.last_error
                """,
                (source_id, now, error[:1000]),
            )
        return self.source_state(source_id)

    def set_source_alert(self, source_id: str, active: bool) -> None:
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO source_state(source_id, consecutive_failures, alert_active)
                VALUES(?, 0, ?)
                ON CONFLICT(source_id) DO UPDATE SET alert_active = excluded.alert_active
                """,
                (source_id, 1 if active else 0),
            )

    def count_source_items(self) -> int:
        with self.connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM source_items").fetchone()[0])


def _event_from_row(row: sqlite3.Row) -> EventRecord:
    return EventRecord(
        id=int(row["id"]),
        title=str(row["title"]),
        normalized_title=str(row["normalized_title"]),
        event_date=_parse_iso_date(row["event_date"]),
        start_time=row["start_time"],
        end_date=_parse_iso_date(row["end_date"]),
        end_time=row["end_time"],
        display_time=str(row["display_time"] or ""),
        location=str(row["location"] or ""),
        speaker=str(row["speaker"] or ""),
        host=str(row["host"] or ""),
        status=str(row["status"]),
    )


def _source_state_from_row(row: sqlite3.Row) -> SourceState:
    return SourceState(
        source_id=str(row["source_id"]),
        consecutive_failures=int(row["consecutive_failures"]),
        alert_active=bool(row["alert_active"]),
        last_success_at=row["last_success_at"],
        last_attempt_at=row["last_attempt_at"],
        last_error=row["last_error"],
    )


def _iso_date(value) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_iso_date(value: str | None):
    return date.fromisoformat(value) if value else None

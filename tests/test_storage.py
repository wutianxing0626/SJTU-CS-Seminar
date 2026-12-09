from __future__ import annotations

from datetime import date

from seminar_notify.storage import Storage

from conftest import make_item


def test_source_url_is_unique_and_fuzzy_events_merge(tmp_path):
    storage = Storage(tmp_path / "events.db", similarity_threshold=0.9)
    storage.initialize()
    cs_item = make_item(
        "cs", "计算机学院", "Parallel Blockchain Applications", url_id="10"
    )
    soai_item = make_item(
        "soai", "人工智能学院", "Parallel Blockchains Applications", url_id="20"
    )

    first = storage.ingest_items([cs_item])
    second = storage.ingest_items([soai_item])
    repeated = storage.ingest_items([cs_item])

    assert len(first.new_event_ids) == 1
    assert second.new_event_ids == []
    assert repeated.new_items == 0
    assert storage.count_source_items() == 2
    assert len(storage.all_events()) == 1
    pending = storage.pending_events()
    assert len(pending) == 1
    assert {source["source_id"] for source in pending[0].sources} == {"cs", "soai"}


def test_missing_date_never_cross_source_merges(tmp_path):
    storage = Storage(tmp_path / "events.db")
    storage.initialize()
    cs_item = make_item(
        "cs", "计算机学院", "Same title", event_date=None, start_time=None, url_id="11"
    )
    soai_item = make_item(
        "soai",
        "人工智能学院",
        "Same title",
        event_date=None,
        start_time=None,
        url_id="21",
    )
    storage.ingest_items([cs_item, soai_item])
    assert len(storage.all_events()) == 2


def test_same_title_different_date_or_start_is_distinct(tmp_path):
    storage = Storage(tmp_path / "events.db")
    storage.initialize()
    a = make_item(
        "cs", "计算机学院", "Same title", event_date=date(2026, 11, 1), url_id="12"
    )
    b = make_item(
        "cs", "计算机学院", "Same title", event_date=date(2026, 11, 2), url_id="13"
    )
    c = make_item(
        "cs",
        "计算机学院",
        "Same title",
        event_date=date(2026, 11, 1),
        start_time="16:00",
        url_id="14",
    )
    storage.ingest_items([a, b, c])
    assert len(storage.all_events()) == 3


def test_existing_item_change_becomes_pending_update_once(tmp_path):
    storage = Storage(tmp_path / "events.db")
    storage.initialize()
    original = make_item(
        "jhc",
        "John 中心",
        "A changing seminar",
        url_id="2026/0910/276.html",
        location="1319",
        speaker="Speaker A",
        abstract="Original abstract",
    )
    storage.ingest_items([original], baseline=True)

    changed = make_item(
        "jhc",
        "John 中心",
        "A changing seminar",
        start_time="16:00",
        url_id="2026/0910/276.html",
        location="Room 200",
        speaker="Speaker B",
        abstract="Updated abstract",
    )
    result = storage.ingest_items([changed])

    event = storage.pending_events()[0]
    assert result.new_event_ids == []
    assert result.updated_event_ids == [event.id]
    assert event.pending_kind == "updated"
    assert event.pending_change_fields == ["time", "location", "speaker"]
    assert event.abstract == "Updated abstract"

    storage.mark_events_notified([event.id])
    repeated = storage.ingest_items([changed])
    assert repeated.updated_event_ids == []
    assert storage.pending_events() == []


def test_initialize_migrates_existing_database_columns(tmp_path):
    path = tmp_path / "events.db"
    storage = Storage(path)
    storage.initialize()
    with storage.connect() as db:
        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(events)")
        }
    assert {"abstract", "pending_kind", "pending_change_fields"} <= columns

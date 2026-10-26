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

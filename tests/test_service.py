from __future__ import annotations

from dataclasses import replace
from datetime import date

from seminar_notify.config import load_config
from seminar_notify.service import SeminarService
from seminar_notify.storage import Storage

from conftest import FakeNotifier, FixedClock, ScriptedFetcher, make_item


def _service(app_config, fetcher, notifier, max_chars=12000):
    config = replace(app_config, max_message_chars=max_chars)
    return SeminarService(
        config,
        storage=Storage(config.database_path, config.title_similarity_threshold),
        fetcher=fetcher,
        notifier=notifier,
        now=FixedClock(),
    )


def _baseline(service, fetcher):
    """Prime empty successful source results, then run a build-time-like service."""
    for source in service.config.sources:
        fetcher.add(source.id, source.name, [])
    return service.run_once()


def test_first_run_is_silent_and_duplicate_scan_sends_nothing(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    item = make_item("cs", "计算机学院", "Existing lecture", url_id="100")
    fetcher.add("cs", "计算机学院", [item])
    fetcher.add("soai", "人工智能学院", [])

    report = service.run_once()
    assert report.baseline_created
    assert report.messages_sent == 0
    assert notifier.messages == []
    assert service.storage.has_baseline()

    report = service.run_once()
    assert report.new_events == 0
    assert len(notifier.messages) == 1
    assert "没有需要通知的新讲座" in notifier.messages[0]
    assert "<at" not in notifier.messages[0]


def test_new_event_is_one_summary_and_survives_restart(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)

    new_item = make_item(
        "cs",
        "计算机学院",
        "A brand new seminar",
        event_date=date(2026, 11, 20),
        abstract="This should not be included in the notification.",
        url_id="101",
    )
    fetcher.add("cs", "计算机学院", [new_item])
    report = service.run_once()
    assert report.new_events == 1
    assert report.messages_sent == 1
    assert len(notifier.messages) == 1
    assert "A brand new seminar" in notifier.messages[0]
    assert "详情：" in notifier.messages[0]
    assert "摘要：" not in notifier.messages[0]
    assert '<at user_id="all">所有人</at>' in notifier.messages[0]

    restarted = _service(app_config, fetcher, notifier)
    report = restarted.run_once()
    assert report.new_events == 0
    assert len(notifier.messages) == 2
    assert "没有需要通知的新讲座" in notifier.messages[-1]


def test_startup_immediately_scans_when_baseline_exists(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add(
        "cs",
        "计算机学院",
        [make_item("cs", "计算机学院", "Restart supplement", url_id="450")],
    )

    restarted = _service(app_config, fetcher, notifier)
    report = restarted.startup()
    assert report.mode == "startup"
    assert report.messages_sent == 1
    assert "Restart supplement" in notifier.messages[-1]


def test_startup_without_new_events_stays_silent(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    for source in service.config.sources:
        fetcher.add(source.id, source.name, [])

    report = service.startup()

    assert report.mode == "startup"
    assert report.messages_sent == 0
    assert notifier.messages == []


def test_partial_source_failure_does_not_send_no_new_notice(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="timeout")
    fetcher.add("soai", "人工智能学院", [])

    report = service.run_once()

    assert report.messages_sent == 0
    assert all("没有需要通知的新讲座" not in message for message in notifier.messages)
    assert any("本轮抓取失败" in message for message in notifier.messages)


def test_expired_event_is_suppressed_but_nonexpired_missing_date_is_sent(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    expired = make_item(
        "cs",
        "计算机学院",
        "Expired event",
        event_date=date(2026, 10, 10),
        url_id="102",
    )
    undated = make_item(
        "soai",
        "人工智能学院",
        "Undated event",
        event_date=None,
        start_time=None,
        url_id="202",
    )
    fetcher.add("cs", "计算机学院", [expired])
    fetcher.add("soai", "人工智能学院", [undated])

    report = service.run_once()
    assert report.suppressed_events == 1
    assert report.messages_sent == 1
    assert "Undated event" in notifier.messages[-1]
    assert "Expired event" not in notifier.messages[-1]
    statuses = {event.title: event.status for event in service.storage.all_events()}
    assert statuses["Expired event"] == "suppressed"
    assert statuses["Undated event"] == "notified"


def test_cross_source_duplicate_produces_one_event(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    cs_item = make_item(
        "cs",
        "计算机学院",
        "Parallel Blockchain Applications",
        event_date=date(2026, 11, 21),
        url_id="103",
    )
    soai_item = make_item(
        "soai",
        "人工智能学院",
        "Parallel Blockchains Applications",
        event_date=date(2026, 11, 21),
        url_id="203",
    )
    fetcher.add("cs", "计算机学院", [cs_item])
    fetcher.add("soai", "人工智能学院", [soai_item])

    report = service.run_once()
    assert report.new_events == 1
    assert report.messages_sent == 1
    assert "计算机学院、人工智能学院" in notifier.messages[0]


def test_webhook_failure_keeps_event_pending_then_retries(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add(
        "cs",
        "计算机学院",
        [
            make_item(
                "cs",
                "计算机学院",
                "Retry me",
                event_date=date(2026, 11, 22),
                url_id="104",
            )
        ],
    )
    notifier.failures = 1
    report = service.run_once()
    assert report.messages_sent == 0
    assert service.storage.pending_events()[0].title == "Retry me"

    report = service.run_once()
    assert report.messages_sent == 1
    assert service.storage.pending_events() == []


def test_one_source_failure_does_not_block_the_other(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="timeout")
    fetcher.add(
        "soai",
        "人工智能学院",
        [make_item("soai", "人工智能学院", "Still delivered", url_id="205")],
    )
    report = service.run_once()
    assert report.messages_sent == 1
    assert report.alerts_sent is True
    assert service.storage.source_state("cs").consecutive_failures == 1
    assert any("Still delivered" in message for message in notifier.messages)
    assert any(
        '<at user_id="ou_test_user">管理员</at>' in message
        for message in notifier.messages
    )


def test_first_failure_alerts_once_and_recovery_alert(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="connection refused")
    first = service.run_once()
    assert first.alerts_sent is True
    assert "本轮抓取失败" in notifier.messages[-1]
    second = service.run_once()
    assert second.alerts_sent is False
    third = service.run_once()
    assert third.alerts_sent is False
    fetcher.add("cs", "计算机学院", [])
    recovered = service.run_once()
    assert recovered.alerts_sent is True
    assert "恢复" in notifier.messages[-1]


def test_all_sources_failed_sends_alert(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="down")
    fetcher.add("soai", "人工智能学院", error="down")
    report = service.run_once()
    assert report.alerts_sent is True
    assert "全部信源失败" in notifier.messages[-1]


def test_continuing_all_source_failure_does_not_repeat_global_alert(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="down")
    fetcher.add("soai", "人工智能学院", error="down")

    message_count = len(notifier.messages)
    first = service.run_once()
    second = service.run_once()

    assert first.alerts_sent is True
    assert second.alerts_sent is False
    assert len(notifier.messages) == message_count + 1


def test_long_message_is_explicitly_chunked(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier, max_chars=140)
    _baseline(service, fetcher)
    items = [
        make_item(
            "cs",
            "计算机学院",
            f"Long title {index} " + "x" * 30,
            url_id=str(300 + index),
        )
        for index in range(3)
    ]
    fetcher.add("cs", "计算机学院", items)
    report = service.run_once()
    assert report.messages_sent >= 2
    assert all(len(message) <= 140 for message in notifier.messages)
    assert any("/" in message for message in notifier.messages)


def test_partial_chunk_failure_does_not_mark_event_notified(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier, max_chars=260)
    _baseline(service, fetcher)
    item = make_item(
        "cs",
        "计算机学院",
        "Oversized " + "非常长的标题" * 50,
        url_id="400",
    )
    fetcher.add("cs", "计算机学院", [item])
    notifier.fail_on_attempts = {2}

    report = service.run_once()
    assert report.messages_sent >= 1
    assert len(service.storage.pending_events()) == 1


def test_dry_run_does_not_create_database(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    for source in app_config.sources:
        fetcher.add(source.id, source.name, [])
    service = SeminarService(
        app_config,
        fetcher=fetcher,
        notifier=FakeNotifier(),
        initialize_storage=False,
    )
    report = service.dry_run()
    assert report.mode == "dry-run"
    assert not app_config.database_path.exists()


def test_latest_query_orders_by_event_date_and_includes_links(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    service.storage.initialize()
    items = [
        make_item(
            "cs",
            "计算机学院",
            f"Event {day}",
            event_date=date(2026, 10, day),
            abstract=f"Abstract for event {day}",
            url_id=f"50{day}",
        )
        for day in (21, 27, 23, 25)
    ]
    items.append(
        make_item(
            "cs",
            "计算机学院",
            "Undated event",
            event_date=None,
            start_time=None,
            url_id="599",
        )
    )
    service.storage.ingest_items(items)

    messages = service.latest_query_messages(3)
    text = messages[0].text
    assert text.index("Event 27") < text.index("Event 25")
    assert text.index("Event 25") < text.index("Event 23")
    assert "Event 21" not in text
    assert "Undated event" not in text
    assert "时间：" in text
    assert "地点：" in text
    assert "详情：" in text
    assert "摘要：" not in text
    assert "<at" not in text


def test_upcoming_and_today_queries_apply_time_windows(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    service.storage.initialize()
    service.storage.ingest_items(
        [
            make_item(
                "cs",
                "计算机学院",
                "Later today",
                event_date=date(2026, 10, 26),
                start_time="10:00",
                url_id="601",
            ),
            make_item(
                "cs",
                "计算机学院",
                "Already started",
                event_date=date(2026, 10, 26),
                start_time="08:00",
                url_id="602",
            ),
            make_item(
                "cs",
                "计算机学院",
                "Window edge",
                event_date=date(2026, 11, 2),
                start_time="08:00",
                url_id="603",
            ),
            make_item(
                "cs",
                "计算机学院",
                "Outside window",
                event_date=date(2026, 11, 2),
                start_time="10:00",
                url_id="604",
            ),
        ]
    )

    upcoming = service.upcoming_events(7)
    assert {event.title for event in upcoming} == {"Later today", "Window edge"}
    today = service.today_events()
    assert [event.title for event in today] == ["Later today"]


def test_query_and_source_status_messages_do_not_mention_anyone(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    service.storage.initialize()

    messages = service.latest_query_messages(5)
    assert "暂无符合条件的讲座" in messages[0].text
    assert "<at" not in messages[0].text
    status = service.source_status_messages()[0].text
    assert "计算机学院：尚未检查" in status
    assert "<at" not in status


def test_three_style_test_messages_use_the_expected_mentions(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)

    service.send_style_test("summary")
    service.send_style_test("alert")
    service.send_style_test("query")

    assert '<at user_id="all">所有人</at>' in notifier.messages[0]
    assert '<at user_id="ou_test_user">管理员</at>' in notifier.messages[1]
    assert "<at" not in notifier.messages[2]


def test_existing_source_item_change_sends_update_summary(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    original = make_item(
        "cs",
        "计算机学院",
        "Updated lecture",
        location="Old room",
        speaker="Speaker A",
        abstract="Original abstract",
        url_id="700",
    )
    fetcher.add("cs", "计算机学院", [original])
    fetcher.add("soai", "人工智能学院", [])
    service.run_once()

    changed = make_item(
        "cs",
        "计算机学院",
        "Updated lecture",
        start_time="16:00",
        location="New room",
        speaker="Speaker B",
        abstract="Updated abstract",
        url_id="700",
    )
    fetcher.add("cs", "计算机学院", [changed])
    fetcher.add("soai", "人工智能学院", [])
    report = service.run_once()

    assert report.new_events == 0
    assert report.updated_events == 1
    assert len(notifier.messages) == 1
    message = notifier.messages[0]
    assert "【讲座更新】" in message
    assert "变更：时间、地点、主讲人" in message
    assert "New room" in message
    assert "Speaker B" in message
    assert "摘要：" not in message
    assert '<at user_id="all">所有人</at>' in message


def test_new_source_is_silent_when_global_baseline_already_exists(app_config):
    base_fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    base_service = _service(app_config, base_fetcher, notifier)
    _baseline(base_service, base_fetcher)

    jhc_source = next(
        source
        for source in load_config("config.json").sources
        if source.id == "jhc"
    )
    config_with_jhc = replace(
        app_config, sources=(*app_config.sources, jhc_source)
    )
    fetcher = ScriptedFetcher(["cs", "soai", "jhc"])
    service = SeminarService(
        config_with_jhc,
        storage=Storage(
            config_with_jhc.database_path,
            config_with_jhc.title_similarity_threshold,
        ),
        fetcher=fetcher,
        notifier=notifier,
        now=FixedClock(),
    )
    for source in config_with_jhc.sources:
        if source.id != "jhc":
            fetcher.add(source.id, source.name, [])
    fetcher.add(
        "jhc",
        "John 中心",
        [
            make_item(
                "jhc",
                "John 中心",
                "Existing JHC seminar",
                url_id="2026/0910/276.html",
            )
        ],
    )

    report = service.startup()

    assert report.baseline_created is False
    assert report.messages_sent == 0
    assert notifier.messages == []
    assert service.storage.has_source_baseline("jhc")
    assert service.storage.all_events()[0].status == "baseline"


def test_upgrade_does_not_suppress_new_items_from_existing_sources(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    service.storage.set_meta("source_baseline:cs", None)

    fetcher.add(
        "cs",
        "计算机学院",
        [
            make_item(
                "cs",
                "计算机学院",
                "Published during upgrade",
                event_date=date(2026, 10, 27),
                url_id="701",
            )
        ],
    )
    fetcher.add("soai", "人工智能学院", [])
    report = service.run_once()

    assert report.new_events == 1
    assert "Published during upgrade" in notifier.messages[0]
    assert service.storage.has_source_baseline("cs")

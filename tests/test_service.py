from __future__ import annotations

from dataclasses import replace
from datetime import date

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
    assert notifier.messages == []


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
        url_id="101",
    )
    fetcher.add("cs", "计算机学院", [new_item])
    report = service.run_once()
    assert report.new_events == 1
    assert report.messages_sent == 1
    assert len(notifier.messages) == 1
    assert "A brand new seminar" in notifier.messages[0]
    assert "详情：" in notifier.messages[0]

    restarted = _service(app_config, fetcher, notifier)
    report = restarted.run_once()
    assert report.new_events == 0
    assert len(notifier.messages) == 1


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
    assert report.alerts_sent is False
    assert service.storage.source_state("cs").consecutive_failures == 1
    assert "Still delivered" in notifier.messages[-1]


def test_two_consecutive_failures_alert_once_and_recovery_alert(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    notifier = FakeNotifier()
    service = _service(app_config, fetcher, notifier)
    _baseline(service, fetcher)
    fetcher.add("cs", "计算机学院", error="connection refused")
    first = service.run_once()
    assert first.alerts_sent is False
    second = service.run_once()
    assert second.alerts_sent is True
    assert "连续 2 轮" in notifier.messages[-1]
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
    assert any("/" in message.splitlines()[0] for message in notifier.messages)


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

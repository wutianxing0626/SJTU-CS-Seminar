from __future__ import annotations

from seminar_notify.service import SeminarService
from seminar_notify.storage import Storage
from seminar_notify.web import create_app

from conftest import FakeNotifier, FixedClock, ScriptedFetcher


def _app(app_config):
    fetcher = ScriptedFetcher(["cs", "soai"])
    for source in app_config.sources:
        fetcher.add(source.id, source.name, [])
    notifier = FakeNotifier()
    service = SeminarService(
        app_config,
        storage=Storage(app_config.database_path),
        fetcher=fetcher,
        notifier=notifier,
        now=FixedClock(),
    )
    return (
        create_app(app_config, service=service, start_scheduler=False),
        service,
        notifier,
    )


def test_health_and_manual_api_do_not_expose_webhook(app_config):
    app, service, notifier = _app(app_config)
    client = app.test_client()

    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"
    assert "example.invalid" not in response.get_data(as_text=True)

    response = client.post("/run-once")
    assert response.status_code == 200
    assert response.get_json()["baseline_created"] is True

    response = client.post("/send-test")
    assert response.status_code == 200
    assert notifier.messages[-1].startswith("【上海交大讲座通知】")


def test_old_config_and_timer_endpoints_are_removed(app_config):
    app, _, _ = _app(app_config)
    client = app.test_client()
    for method, path in (
        ("get", "/get_config"),
        ("post", "/set_config"),
        ("post", "/start_timer"),
        ("post", "/stop_timer"),
        ("post", "/update_seminars"),
    ):
        response = getattr(client, method)(path)
        assert response.status_code == 404


def test_concurrent_run_returns_409(app_config):
    app, service, _ = _app(app_config)
    with service.run_lock:
        response = app.test_client().post("/run-once")
    assert response.status_code == 409

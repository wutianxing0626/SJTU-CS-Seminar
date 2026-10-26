from __future__ import annotations

from seminar_notify import __main__ as cli
from seminar_notify.service import MessageChunk


class FakeService:
    def __init__(self):
        self.sent: list[tuple[str, list[MessageChunk]]] = []
        self.style_tests: list[str] = []

    def latest_query_messages(self, limit):
        return [MessageChunk(f"recent {limit}", [])]

    def upcoming_query_messages(self, days):
        return [MessageChunk(f"upcoming {days}", [])]

    def today_query_messages(self):
        return [MessageChunk("today", [])]

    def source_status_messages(self):
        return [MessageChunk("sources", [])]

    def send_query_messages(self, kind, chunks):
        self.sent.append((kind, chunks))

    def send_style_test(self, kind):
        self.style_tests.append(kind)


def test_latest_preview_prints_without_sending(app_config, monkeypatch, capsys):
    fake = FakeService()
    monkeypatch.setattr(cli, "load_config", lambda _: app_config)
    monkeypatch.setattr(cli, "SeminarService", lambda *args, **kwargs: fake)

    assert cli.main(["latest", "--preview"]) == 0

    assert fake.sent == []
    assert "recent 5" in capsys.readouterr().out


def test_query_sends_by_default(app_config, monkeypatch):
    fake = FakeService()
    monkeypatch.setattr(cli, "load_config", lambda _: app_config)
    monkeypatch.setattr(cli, "SeminarService", lambda *args, **kwargs: fake)

    assert cli.main(["upcoming", "--days", "3"]) == 0

    assert fake.sent[0][0] == "query-upcoming"
    assert fake.sent[0][1][0].text == "upcoming 3"


def test_style_test_command_accepts_three_kinds(app_config, monkeypatch):
    fake = FakeService()
    monkeypatch.setattr(cli, "load_config", lambda _: app_config)
    monkeypatch.setattr(cli, "SeminarService", lambda *args, **kwargs: fake)

    for kind in ("summary", "alert", "query"):
        assert cli.main(["test-message", "--kind", kind]) == 0

    assert fake.style_tests == ["summary", "alert", "query"]

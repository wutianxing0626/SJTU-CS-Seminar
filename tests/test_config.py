from __future__ import annotations

from pathlib import Path

import pytest

from seminar_notify.config import ConfigError, load_config


def test_webhook_requires_personal_alert_open_id(monkeypatch):
    monkeypatch.setenv("FEISHU_WEBHOOK_URL", "https://example.invalid/hook")
    monkeypatch.delenv("FEISHU_ALERT_MENTION_OPEN_ID", raising=False)

    with pytest.raises(ConfigError, match="FEISHU_ALERT_MENTION_OPEN_ID"):
        load_config(Path("config.json"))


def test_personal_alert_mention_configuration_is_loaded(monkeypatch):
    monkeypatch.setenv("FEISHU_WEBHOOK_URL", "https://example.invalid/hook")
    monkeypatch.setenv("FEISHU_ALERT_MENTION_OPEN_ID", "ou_test")

    config = load_config(Path("config.json"))

    assert config.alert_mention_open_id == "ou_test"


def test_jhc_seminar_source_is_configured():
    config = load_config(Path("config.json"))
    jhc = next(source for source in config.sources if source.id == "jhc")

    assert jhc.adapter == "jhc"
    assert jhc.url == "https://jhc.sjtu.edu.cn/seminar/"
    assert jhc.page_limit == 2

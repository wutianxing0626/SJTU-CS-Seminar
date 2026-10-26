from __future__ import annotations

import pytest

from seminar_notify.notifier import (
    FeishuNotifier,
    NotifierError,
    mention_all,
    mention_user,
)


class Response:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self.payload = payload if payload is not None else {"code": 0}
        self.json_error = json_error

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        if self.json_error:
            raise ValueError("bad json")
        return self.payload


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.posts = []

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return self.responses.pop(0)


def test_retries_http_errors_three_times():
    session = Session([Response(500), Response(503), Response(200)])
    sleeps = []
    notifier = FeishuNotifier(
        "https://example.invalid/hook", session=session, sleep=sleeps.append
    )
    notifier.send_text("hello")
    assert len(session.posts) == 3
    assert sleeps == [1.0, 2.0]
    assert session.posts[0][1]["json"]["msg_type"] == "text"


def test_feishu_business_error_retries_and_then_fails():
    session = Session(
        [Response(payload={"code": 19002, "msg": "invalid webhook"}) for _ in range(3)]
    )
    notifier = FeishuNotifier(
        "https://example.invalid/hook", session=session, sleep=lambda _: None
    )
    with pytest.raises(NotifierError, match="19002"):
        notifier.send_text("hello")
    assert len(session.posts) == 3


def test_success_status_code_variant():
    session = Session([Response(payload={"StatusCode": 0, "StatusMessage": "success"})])
    FeishuNotifier("https://example.invalid/hook", session=session).send_text("hello")
    assert len(session.posts) == 1


def test_missing_webhook_is_rejected():
    with pytest.raises(NotifierError, match="FEISHU_WEBHOOK_URL"):
        FeishuNotifier(None).send_text("hello")


def test_mention_markup_is_explicit():
    assert mention_all() == '<at user_id="all">所有人</at>'
    assert mention_user("ou_test", "测试用户") == '<at user_id="ou_test">测试用户</at>'

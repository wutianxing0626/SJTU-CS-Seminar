from __future__ import annotations

from html import escape
import time
from typing import Callable

import requests


class NotifierError(RuntimeError):
    pass


def mention_all() -> str:
    return '<at user_id="all">所有人</at>'


def mention_user(open_id: str, name: str = "管理员") -> str:
    return f'<at user_id="{escape(open_id, quote=True)}">{escape(name)}</at>'


class FeishuNotifier:
    def __init__(
        self,
        webhook_url: str | None,
        retries: int = 3,
        timeout_seconds: float = 10,
        sleep: Callable[[float], None] = time.sleep,
        session: requests.Session | None = None,
    ) -> None:
        self.webhook_url = webhook_url
        self.retries = retries
        self.timeout_seconds = timeout_seconds
        self.sleep = sleep
        self.session = session or requests.Session()

    def send_text(self, text: str) -> None:
        if not self.webhook_url:
            raise NotifierError("未配置 FEISHU_WEBHOOK_URL")
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.post(
                    self.webhook_url,
                    json={"msg_type": "text", "content": {"text": text}},
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                business_code = payload.get("code", payload.get("StatusCode"))
                if business_code is not None and int(business_code) != 0:
                    message = (
                        payload.get("msg") or payload.get("StatusMessage") or "未知错误"
                    )
                    raise NotifierError(f"飞书返回业务错误 {business_code}: {message}")
                return
            except (requests.RequestException, ValueError, NotifierError) as exc:
                last_error = exc
                if attempt < self.retries:
                    self.sleep(float(attempt))
        raise NotifierError(
            f"飞书通知发送失败（已尝试 {self.retries} 次）: {last_error}"
        ) from last_error

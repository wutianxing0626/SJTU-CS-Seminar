from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT_DIR = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class RequestConfig:
    timeout_seconds: float = 15.0
    retries: int = 3
    interval_seconds: float = 1.5
    user_agent: str = "SJTU-CS-Seminar/2.0"


@dataclass(frozen=True)
class SourceConfig:
    id: str
    name: str
    url: str
    adapter: str
    page_limit: int = 10


@dataclass(frozen=True)
class AppConfig:
    timezone: str
    schedule_times: tuple[str, ...]
    sources: tuple[SourceConfig, ...]
    exclude_keywords: tuple[str, ...]
    title_similarity_threshold: float
    max_pages: int
    request: RequestConfig
    max_message_chars: int
    database_path: Path
    log_path: Path
    webhook_url: str | None
    alert_mention_open_id: str | None

    @property
    def timezone_info(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def load_config(path: str | Path | None = None) -> AppConfig:
    config_path = Path(path or os.getenv("CONFIG_PATH", ROOT_DIR / "config.json"))
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"无法读取配置文件 {config_path}: {exc}") from exc

    timezone = str(raw.get("timezone", "Asia/Shanghai"))
    try:
        ZoneInfo(timezone)
    except Exception as exc:
        raise ConfigError(f"无效时区: {timezone}") from exc

    schedule_times = tuple(
        str(value) for value in raw.get("schedule_times", ["10:00", "22:00"])
    )
    if not schedule_times or any(
        not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value)
        for value in schedule_times
    ):
        raise ConfigError("schedule_times 必须是 HH:MM 格式")
    if len(set(schedule_times)) != len(schedule_times):
        raise ConfigError("schedule_times 不能包含重复时间")

    request_raw = raw.get("request", {})
    try:
        request = RequestConfig(
            timeout_seconds=float(request_raw.get("timeout_seconds", 15)),
            retries=int(request_raw.get("retries", 3)),
            interval_seconds=float(request_raw.get("interval_seconds", 1.5)),
            user_agent=str(request_raw.get("user_agent", "SJTU-CS-Seminar/2.0")),
        )
    except (TypeError, ValueError, AttributeError) as exc:
        raise ConfigError("request 配置必须是有效数值") from exc
    if (
        request.timeout_seconds <= 0
        or request.retries < 1
        or request.interval_seconds < 0
    ):
        raise ConfigError("请求参数超出有效范围")

    sources = []
    for source in raw.get("sources", []):
        try:
            sources.append(
                SourceConfig(
                    id=str(source["id"]),
                    name=str(source["name"]),
                    url=str(source["url"]),
                    adapter=str(source["adapter"]),
                    page_limit=int(source.get("page_limit", raw.get("max_pages", 10))),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"无效信源配置: {source}") from exc
    if not sources or len({source.id for source in sources}) != len(sources):
        raise ConfigError("至少需要一个信源，且信源 id 必须唯一")
    if any(source.page_limit < 1 for source in sources):
        raise ConfigError("page_limit 必须大于 0")

    try:
        threshold = float(raw.get("title_similarity_threshold", 0.9))
        max_pages = int(raw.get("max_pages", 10))
        max_message_chars = int(raw.get("max_message_chars", 12000))
    except (TypeError, ValueError) as exc:
        raise ConfigError("去重阈值、分页上限和消息长度必须是数值") from exc
    if not 0 < threshold <= 1:
        raise ConfigError("title_similarity_threshold 必须在 (0, 1] 内")
    if max_pages < 1:
        raise ConfigError("max_pages 必须大于 0")
    if max_message_chars < 200:
        raise ConfigError("max_message_chars 必须至少为 200")
    exclude_keywords = tuple(
        str(value) for value in raw.get("exclude_keywords", ["全球午餐会"])
    )
    if any(not keyword.strip() for keyword in exclude_keywords):
        raise ConfigError("exclude_keywords 不能包含空字符串")

    data_dir = Path(os.getenv("DATA_DIR", ROOT_DIR / "data"))
    database_path = Path(os.getenv("DATABASE_PATH", data_dir / "seminars.db"))
    log_path = Path(os.getenv("LOG_PATH", data_dir / "seminar-notify.log"))
    webhook_url = os.getenv("FEISHU_WEBHOOK_URL", "").strip() or None
    alert_mention_open_id = (
        os.getenv("FEISHU_ALERT_MENTION_OPEN_ID", "").strip() or None
    )
    if webhook_url and alert_mention_open_id is None:
        raise ConfigError(
            "已配置 FEISHU_WEBHOOK_URL 时必须配置 "
            "FEISHU_ALERT_MENTION_OPEN_ID，用于个人告警"
        )

    return AppConfig(
        timezone=timezone,
        schedule_times=schedule_times,
        sources=tuple(sources),
        exclude_keywords=exclude_keywords,
        title_similarity_threshold=threshold,
        max_pages=max_pages,
        request=request,
        max_message_chars=max_message_chars,
        database_path=database_path,
        log_path=log_path,
        webhook_url=webhook_url,
        alert_mention_open_id=alert_mention_open_id,
    )

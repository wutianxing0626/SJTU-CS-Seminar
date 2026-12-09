from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Callable, Protocol
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag

from .config import AppConfig, SourceConfig
from .models import SourceFetchResult, SourceItem


class SourceError(RuntimeError):
    pass


class TextClient(Protocol):
    def get_text(self, url: str) -> str: ...


class HttpClient:
    def __init__(
        self,
        timeout_seconds: float,
        retries: int,
        user_agent: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self.sleep = sleep

    def get_text(self, url: str) -> str:
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.get(url, timeout=self.timeout_seconds)
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    raise SourceError(f"HTTP {response.status_code}")
                response.raise_for_status()
                response.encoding = response.apparent_encoding or response.encoding
                return response.text
            except (requests.RequestException, SourceError) as exc:
                last_error = exc
                if attempt < self.retries:
                    self.sleep(float(attempt))
        raise SourceError(f"请求失败 {url}: {last_error}") from last_error


@dataclass
class ParsedPage:
    items: list[SourceItem]
    page_links: dict[int, str]
    page_count: int


def normalize_title(title: str) -> str:
    value = unicodedata.normalize("NFKC", title).lower()
    value = "".join(character if character.isalnum() else " " for character in value)
    return " ".join(value.split())


def parse_time_text(value: str) -> dict[str, object]:
    text = " ".join(value.split())
    result: dict[str, object] = {"display_time": text}
    match = re.search(r"(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})日?", text)
    if not match:
        return result
    year, month, day = (int(part) for part in match.groups())
    try:
        event_date = date(year, month, day)
    except ValueError:
        return result
    result["event_date"] = event_date

    remainder = text[match.end() :]
    clock_matches = re.findall(
        r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)", remainder
    )
    if clock_matches:
        result["start_time"] = f"{int(clock_matches[0][0]):02d}:{clock_matches[0][1]}"
        if len(clock_matches) > 1:
            result["end_time"] = f"{int(clock_matches[1][0]):02d}:{clock_matches[1][1]}"

    end_date_match = re.match(r"\s*[-–—~至]\s*(\d{1,2})(?!\d)", remainder)
    if end_date_match:
        end_day = int(end_date_match.group(1))
        try:
            result["end_date"] = date(year, month, end_day)
        except ValueError:
            pass
    return result


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _extract_fields(nodes: list[Tag]) -> dict[str, str]:
    fields: dict[str, str] = {}
    labels = {
        "时间": "time",
        "地点": "location",
        "报告人": "speaker",
        "主讲人": "speaker",
        "主持人": "host",
    }
    for node in nodes:
        value = _text(node)
        for label, key in labels.items():
            label_pattern = r"\s*".join(re.escape(character) for character in label)
            match = re.match(rf"^{label_pattern}\s*[:：]\s*(.*)$", value)
            if match:
                fields[key] = match.group(1).strip()
                break
    return fields


def _parse_cs(
    soup: BeautifulSoup,
    source: SourceConfig,
    excluded: tuple[str, ...],
) -> list[SourceItem]:
    items: list[SourceItem] = []
    for card in soup.select(".ny-con li"):
        link = card.find("a", href=re.compile(r"/xshd/\d+\.html"))
        title_node = card.select_one(".txt .tit")
        if not isinstance(link, Tag) or title_node is None:
            continue
        title = _text(title_node)
        if not title or any(keyword.lower() in title.lower() for keyword in excluded):
            continue
        fields = _extract_fields(list(card.select(".ad p")))
        timing = parse_time_text(fields.get("time", ""))
        items.append(
            SourceItem(
                source_id=source.id,
                source_name=source.name,
                url=urljoin(source.url, str(link.get("href"))),
                title=title,
                event_date=timing.get("event_date"),  # type: ignore[arg-type]
                start_time=timing.get("start_time"),  # type: ignore[arg-type]
                end_date=timing.get("end_date"),  # type: ignore[arg-type]
                end_time=timing.get("end_time"),  # type: ignore[arg-type]
                display_time=str(timing["display_time"]),
                location=fields.get("location", ""),
                speaker=fields.get("speaker", ""),
            )
        )
    return items


def _parse_soai(
    soup: BeautifulSoup,
    source: SourceConfig,
    excluded: tuple[str, ...],
) -> list[SourceItem]:
    items: list[SourceItem] = []
    for link in soup.select("#divresult li a.pd"):
        if not isinstance(link, Tag):
            continue
        title_node = link.select_one(".h3")
        if title_node is None:
            continue
        title = _text(title_node)
        if not title or any(keyword.lower() in title.lower() for keyword in excluded):
            continue
        fields = _extract_fields(list(link.select(".text .p")))
        timing = parse_time_text(fields.get("time", ""))
        items.append(
            SourceItem(
                source_id=source.id,
                source_name=source.name,
                url=urljoin(source.url, str(link.get("href"))),
                title=title,
                event_date=timing.get("event_date"),  # type: ignore[arg-type]
                start_time=timing.get("start_time"),  # type: ignore[arg-type]
                end_date=timing.get("end_date"),  # type: ignore[arg-type]
                end_time=timing.get("end_time"),  # type: ignore[arg-type]
                display_time=str(timing["display_time"]),
                location=fields.get("location", ""),
                speaker=fields.get("speaker", ""),
                host=fields.get("host", ""),
            )
        )
    return items


def _parse_jhc(
    soup: BeautifulSoup,
    source: SourceConfig,
    excluded: tuple[str, ...],
) -> list[SourceItem]:
    items: list[SourceItem] = []
    for card in soup.select("article.post-news"):
        link = card.select_one("h4 a[href]")
        if not isinstance(link, Tag):
            continue
        title = _text(link)
        if not title or any(keyword.lower() in title.lower() for keyword in excluded):
            continue
        meta = list(card.select(".post-news-meta li"))
        date_value = ""
        location = ""
        for item in meta:
            value = _text(item)
            if re.search(r"\d{4}-\d{1,2}-\d{1,2}", value):
                date_value = value
            elif value:
                location = value
        speaker_node = card.select_one(".post-news-body > div > p")
        speaker = _text(speaker_node)
        timing = parse_time_text(date_value)
        items.append(
            SourceItem(
                source_id=source.id,
                source_name=source.name,
                url=urljoin(source.url, str(link.get("href"))),
                title=title,
                event_date=timing.get("event_date"),  # type: ignore[arg-type]
                start_time=timing.get("start_time"),  # type: ignore[arg-type]
                display_time=str(timing["display_time"]),
                location=location,
                speaker=speaker,
            )
        )
    return items


def _cs_page_links(soup: BeautifulSoup, base_url: str) -> tuple[dict[int, str], int]:
    links: dict[int, str] = {}
    for link in soup.select(".fy1 a[href]"):
        number = _text(link)
        if number.isdigit():
            links[int(number)] = urljoin(base_url, str(link.get("href")))
    return links, max(links, default=1)


def _soai_page_links(soup: BeautifulSoup, base_url: str) -> tuple[dict[int, str], int]:
    pagination = soup.select_one("ul.pagination")
    links: dict[int, str] = {}
    if pagination is not None:
        for link in pagination.select("a[href]"):
            number = _text(link)
            if number.isdigit() and number != "0":
                links[int(number)] = urljoin(base_url, str(link.get("href")))
        page_count = int(pagination.get("data-pagecount", max(links, default=1)))
    else:
        page_count = 1
    return links, max(page_count, 1)


def _jhc_page_links(soup: BeautifulSoup, base_url: str) -> tuple[dict[int, str], int]:
    links: dict[int, str] = {}
    for link in soup.select(".page-list a[href]"):
        number = _text(link)
        if number.isdigit():
            links[int(number)] = urljoin(base_url, str(link.get("href")))
    return links, max(links, default=1)


def parse_jhc_detail(
    html: str, source: SourceConfig, fallback: SourceItem
) -> SourceItem:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("main.page-content")
    if main is None:
        raise SourceError(f"{source.name} 详情页缺少正文")

    labels: dict[str, str] = {}
    for heading in main.select("h6"):
        label = _text(heading).rstrip(":")
        wrapper = heading.parent
        if not isinstance(wrapper, Tag):
            continue
        value_node = wrapper.find_next_sibling("div")
        if value_node is not None:
            labels[label.casefold()] = _text(value_node)

    title_node = main.select_one("h3")
    title = _text(title_node) or fallback.title
    timing = _parse_jhc_time(labels.get("time", ""))
    if timing.get("event_date") is None:
        timing = {
            "display_time": fallback.display_time,
            "event_date": fallback.event_date,
            "start_time": fallback.start_time,
        }
    return SourceItem(
        source_id=source.id,
        source_name=source.name,
        url=fallback.url,
        title=title,
        event_date=timing.get("event_date"),  # type: ignore[arg-type]
        start_time=timing.get("start_time"),  # type: ignore[arg-type]
        end_date=timing.get("end_date"),  # type: ignore[arg-type]
        end_time=timing.get("end_time"),  # type: ignore[arg-type]
        display_time=str(timing.get("display_time") or fallback.display_time),
        location=labels.get("location") or fallback.location,
        speaker=labels.get("speaker") or fallback.speaker,
        host=labels.get("host") or fallback.host,
        abstract=labels.get("abstract", ""),
    )


def _parse_jhc_time(value: str) -> dict[str, object]:
    text = " ".join(value.split())
    result: dict[str, object] = {"display_time": text}
    dates = re.findall(r"(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?", text)
    if not dates:
        return result
    try:
        event_date = date(*(int(part) for part in dates[0]))
        result["event_date"] = event_date
        if len(dates) > 1:
            result["end_date"] = date(*(int(part) for part in dates[1]))
    except ValueError:
        return result

    clocks = re.findall(r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)", text)
    if clocks:
        result["start_time"] = f"{int(clocks[0][0]):02d}:{clocks[0][1]}"
        if len(clocks) > 1:
            result["end_time"] = f"{int(clocks[1][0]):02d}:{clocks[1][1]}"
    return result


def parse_page(
    html: str, source: SourceConfig, excluded: tuple[str, ...]
) -> ParsedPage:
    soup = BeautifulSoup(html, "html.parser")
    if source.adapter == "cs":
        items = _parse_cs(soup, source, excluded)
        links, count = _cs_page_links(soup, source.url)
    elif source.adapter == "soai":
        items = _parse_soai(soup, source, excluded)
        links, count = _soai_page_links(soup, source.url)
    elif source.adapter == "jhc":
        items = _parse_jhc(soup, source, excluded)
        links, count = _jhc_page_links(soup, source.url)
    else:
        raise SourceError(f"未知信源适配器: {source.adapter}")
    return ParsedPage(items=items, page_links=links, page_count=count)


class SourceFetcher:
    def __init__(
        self,
        config: AppConfig,
        client: TextClient | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.client = client or HttpClient(
            timeout_seconds=config.request.timeout_seconds,
            retries=config.request.retries,
            user_agent=config.request.user_agent,
            sleep=sleep,
        )
        self.sleep = sleep
        self._has_requested = False

    def _get_text(self, url: str) -> str:
        if self._has_requested:
            self.sleep(self.config.request.interval_seconds)
        self._has_requested = True
        return self.client.get_text(url)

    def fetch(self, source: SourceConfig) -> SourceFetchResult:
        try:
            first_html = self._get_text(source.url)
            first_page = parse_page(first_html, source, self.config.exclude_keywords)
            page_limit = min(source.page_limit, self.config.max_pages)
            target_pages = min(first_page.page_count, page_limit)
            items = list(first_page.items)
            seen_urls = {item.url for item in items}
            for page_number in range(2, target_pages + 1):
                page_url = first_page.page_links.get(page_number)
                if not page_url:
                    raise SourceError(f"{source.name} 无法定位第 {page_number} 页")
                page = parse_page(
                    self._get_text(page_url), source, self.config.exclude_keywords
                )
                for item in page.items:
                    if item.url not in seen_urls:
                        items.append(item)
                        seen_urls.add(item.url)
            if source.adapter == "jhc":
                items = [
                    parse_jhc_detail(self._get_text(item.url), source, item)
                    for item in items
                ]
            return SourceFetchResult(
                source_id=source.id,
                source_name=source.name,
                items=items,
                page_count=first_page.page_count,
                fetched_pages=target_pages,
            )
        except Exception as exc:
            return SourceFetchResult(
                source_id=source.id,
                source_name=source.name,
                items=[],
                page_count=0,
                fetched_pages=0,
                error=str(exc),
            )

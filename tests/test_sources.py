from __future__ import annotations

from dataclasses import replace
from datetime import date

from seminar_notify.config import load_config
from seminar_notify.sources import (
    SourceFetcher,
    parse_jhc_detail,
    parse_page,
    parse_time_text,
)

from conftest import FIXTURES, FixtureClient


def _page(name: str, source, excluded=()):
    return parse_page((FIXTURES / name).read_text(encoding="utf-8"), source, excluded)


def test_full_snapshots_and_expected_counts(app_config):
    cs, soai = app_config.sources
    raw_cs = [
        _page(name, cs)
        for name in (
            "cs_xshd.html",
            "cs_xshd_p2.html",
            "cs_xshd_p3.html",
            "cs_xshd_p4.html",
        )
    ]
    filtered_cs = [
        _page(name, cs, app_config.exclude_keywords)
        for name in (
            "cs_xshd.html",
            "cs_xshd_p2.html",
            "cs_xshd_p3.html",
            "cs_xshd_p4.html",
        )
    ]
    raw_soai = [_page(name, soai) for name in ("soai_xshd.html", "soai_xshd_p2.html")]

    assert [len(page.items) for page in raw_cs] == [18, 18, 18, 12]
    assert sum(len(page.items) for page in raw_cs) == 66
    assert sum(len(page.items) for page in filtered_cs) == 34
    assert all(
        "全球午餐会" not in item.title for page in filtered_cs for item in page.items
    )
    assert [len(page.items) for page in raw_soai] == [12, 6]
    assert sum(len(page.items) for page in raw_soai) == 18


def test_parses_all_visible_fields_without_detail_pages(app_config):
    cs, soai = app_config.sources
    cs_items = _page("cs_xshd.html", cs, app_config.exclude_keywords).items
    soai_items = _page("soai_xshd.html", soai, app_config.exclude_keywords).items

    conference = next(
        item for item in cs_items if item.title == "ACM UbiComp/ISWC 2026"
    )
    assert conference.event_date == date(2026, 10, 11)
    assert conference.end_date == date(2026, 10, 15)
    assert "上海国际会议中心" in conference.location

    talk = soai_items[0]
    assert talk.title == "AI for Reliability"
    assert talk.event_date == date(2026, 7, 22)
    assert talk.start_time == "15:00"
    assert talk.end_time == "17:00"
    assert talk.location == "人工智能学院"
    assert talk.speaker == "Enrico Zio"
    assert talk.host == "严骏驰"


def test_time_parser_handles_ranges_and_missing_dates():
    ranged = parse_time_text("2026-07-22 15:00 - 17:00")
    assert ranged["event_date"] == date(2026, 7, 22)
    assert ranged["start_time"] == "15:00"
    assert ranged["end_time"] == "17:00"

    multi_day = parse_time_text("2026.10.11-15")
    assert multi_day["event_date"] == date(2026, 10, 11)
    assert multi_day["end_date"] == date(2026, 10, 15)

    missing = parse_time_text("时间待定")
    assert "event_date" not in missing


def test_fetcher_discovers_all_pages_and_observes_interval(app_config):
    cs, soai = app_config.sources
    mapping = {
        cs.url: (FIXTURES / "cs_xshd.html").read_text(encoding="utf-8"),
        "https://cs.sjtu.edu.cn/xshd/p2.html": (FIXTURES / "cs_xshd_p2.html").read_text(
            encoding="utf-8"
        ),
        "https://cs.sjtu.edu.cn/xshd/p3.html": (FIXTURES / "cs_xshd_p3.html").read_text(
            encoding="utf-8"
        ),
        "https://cs.sjtu.edu.cn/xshd/p4.html": (FIXTURES / "cs_xshd_p4.html").read_text(
            encoding="utf-8"
        ),
        soai.url: (FIXTURES / "soai_xshd.html").read_text(encoding="utf-8"),
        "https://soai.sjtu.edu.cn/cn/academic/xshd/2": (
            FIXTURES / "soai_xshd_p2.html"
        ).read_text(encoding="utf-8"),
    }
    client = FixtureClient(mapping)
    sleeps: list[float] = []
    fetcher = SourceFetcher(app_config, client=client, sleep=sleeps.append)

    cs_result = fetcher.fetch(cs)
    soai_result = fetcher.fetch(soai)

    assert cs_result.ok and cs_result.page_count == 4 and cs_result.fetched_pages == 4
    assert len(cs_result.items) == 34
    assert (
        soai_result.ok
        and soai_result.page_count == 2
        and soai_result.fetched_pages == 2
    )
    assert len(soai_result.items) == 18
    assert sleeps == [1.5, 1.5, 1.5, 1.5, 1.5]
    assert all(
        "/xshd/" not in url or "/p" in url or url.endswith("xshd.html")
        for url in client.calls[:4]
    )
    assert all("academicdetails" not in url for url in client.calls)


def test_page_limit_is_a_safety_cap(app_config):
    cs, _ = app_config.sources
    limited_config = replace(app_config, max_pages=2)
    first = (FIXTURES / "cs_xshd.html").read_text(encoding="utf-8")
    second = (FIXTURES / "cs_xshd_p2.html").read_text(encoding="utf-8")
    client = FixtureClient(
        {
            cs.url: first,
            "https://cs.sjtu.edu.cn/xshd/p2.html": second,
        }
    )
    result = SourceFetcher(limited_config, client=client, sleep=lambda _: None).fetch(
        cs
    )
    assert result.ok
    assert result.page_count == 4
    assert result.fetched_pages == 2
    assert len(client.calls) == 2


def test_jhc_list_and_detail_fields():
    config = load_config("config.json")
    jhc = next(source for source in config.sources if source.id == "jhc")
    first = _page("jhc_seminar.html", jhc)
    second = _page("jhc_seminar_p2.html", jhc)

    assert first.page_count == 26
    assert [item.title for item in first.items] == [
        "Low-Degree Method and Low-Degree Conjecture",
        "Running an Autonomous Proof-Search Agent",
    ]
    assert first.items[0].event_date == date(2026, 9, 21)
    assert first.items[0].location == "软件大楼专家楼1319会议室"
    assert first.items[0].speaker == "Songtao Mao, Johns Hopkins University"
    assert second.items[0].event_date == date(2026, 6, 5)

    detail = parse_jhc_detail(
        (FIXTURES / "jhc_detail_276.html").read_text(encoding="utf-8"),
        jhc,
        first.items[0],
    )
    assert detail.start_time == "16:00"
    assert detail.end_time == "17:00"
    assert detail.host == "杨宽"
    assert "low-degree method" in detail.abstract


def test_jhc_fetcher_loads_list_pages_and_detail_pages():
    config = load_config("config.json")
    jhc = next(source for source in config.sources if source.id == "jhc")
    mapping = {
        jhc.url: (FIXTURES / "jhc_seminar.html").read_text(encoding="utf-8"),
        "https://jhc.sjtu.edu.cn/seminar/2.html": (
            FIXTURES / "jhc_seminar_p2.html"
        ).read_text(encoding="utf-8"),
        "https://jhc.sjtu.edu.cn/seminar/2026/0910/276.html": (
            FIXTURES / "jhc_detail_276.html"
        ).read_text(encoding="utf-8"),
        "https://jhc.sjtu.edu.cn/seminar/2026/0801/275.html": (
            FIXTURES / "jhc_detail_275.html"
        ).read_text(encoding="utf-8"),
        "https://jhc.sjtu.edu.cn/seminar/2026/0601/274.html": (
            FIXTURES / "jhc_detail_274.html"
        ).read_text(encoding="utf-8"),
    }
    client = FixtureClient(mapping)
    sleeps: list[float] = []
    limited_config = replace(config, sources=(jhc,))
    result = SourceFetcher(
        limited_config, client=client, sleep=sleeps.append
    ).fetch(jhc)

    assert result.ok
    assert result.page_count == 26
    assert result.fetched_pages == 2
    assert len(result.items) == 3
    assert all(item.start_time for item in result.items)
    assert len(client.calls) == 5
    assert sleeps == [1.5, 1.5, 1.5, 1.5]

"""Offline mocked tests for Batch-1 public financial wires & Eastmoney broker reports."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.connectors.research_sources.base import reset_source_cooldowns
from app.connectors.research_sources.extra_public_feeds import (
    fetch_eastmoney_reports,
    fetch_sina_live_flash,
    fetch_ths_stock_flash,
)
from app.connectors.research_sources.public_feeds import collect_public_feeds


def test_batch1_public_wires_and_broker_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_source_cooldowns()

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "zhibo.sina.com.cn" in url:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "data": {
                            "feed": {
                                "list": [
                                    {
                                        "id": "s1",
                                        "create_time": "2026-12-09 15:20:00",
                                        "rich_text": "【工信部：加快算力芯片与光模块产业升级】工信部今日发布算力基建指导意见。",
                                        "docurl": "https://finance.sina.com.cn/s1",
                                        "tag": [{"id": "1", "name": "A股"}],
                                    },
                                    {
                                        "id": "s2",
                                        "create_time": "2026-12-09 15:18:00",
                                        "rich_text": "【某地举办马拉松比赛】今日上午比赛顺利举行。",
                                        "docurl": "",
                                        "tag": [{"id": "8", "name": "其他"}],
                                    },
                                ]
                            }
                        }
                    }
                },
            )
        if "news.10jqka.com.cn" in url:
            return httpx.Response(
                200,
                json={
                    "code": "200",
                    "data": {
                        "list": [
                            {
                                "id": "t1",
                                "title": "*ST高科：首次回购公司股份73万股",
                                "digest": "公司披露回购进展公告。",
                                "ctime": "1796803168",
                                "url": "https://news.10jqka.com.cn/t1.shtml",
                                "tags": [{"name": "公告"}, {"name": "A股"}],
                                "stock": [{"name": "*ST高科", "stockCode": "600730"}],
                            },
                            {
                                "id": "t2",
                                "title": "存储芯片报价继续上调",
                                "digest": "下游模组厂补库意愿回升。",
                                "ctime": "1796803100",
                                "url": "https://news.10jqka.com.cn/t2.shtml",
                                "tags": [{"name": "半导体"}],
                                "stock": [],
                            },
                        ]
                    },
                },
            )
        if "reportapi.eastmoney.com" in url:
            if "qType=0" in url:
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "title": "三季报点评：肉制品放量推动盈利改善",
                                "stockName": "圣农发展",
                                "stockCode": "002299",
                                "orgSName": "太平洋",
                                "researcher": "程晓东",
                                "emRatingName": "买入",
                                "publishDate": "2026-12-09 00:00:00.000",
                                "infoCode": "AP001",
                                "indvInduName": "养殖业",
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "算力液冷行业深度：机柜功耗提升打开增量空间",
                            "stockName": "",
                            "stockCode": "",
                            "orgSName": "中信证券",
                            "researcher": "徐涛",
                            "emRatingName": "",
                            "publishDate": "2026-12-09 00:00:00.000",
                            "infoCode": "AP002",
                            "industryName": "通信设备",
                        }
                    ]
                },
            )
        if "np-listapi.eastmoney.com" in url:
            return httpx.Response(200, json={"data": {"fastNewsList": []}})
        return httpx.Response(503, text="unavailable")

    transport = httpx.MockTransport(_mock_handler)
    real_client = httpx.Client

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    sina = fetch_sina_live_flash("2026-12-09")
    assert len(sina) == 1
    assert sina[0].source_name == "新浪财经7x24"
    assert "算力芯片" in sina[0].title

    ths = fetch_ths_stock_flash("2026-12-09")
    assert len(ths) == 2
    assert ths[0].category == "ANNOUNCEMENT"
    assert ths[0].symbols == ["600730.SH"]
    assert ths[1].category == "FLASH"
    assert ths[1].themes == ["半导体"]

    reports = fetch_eastmoney_reports("2026-12-09")
    assert len(reports) == 2
    assert reports[0].source_name == "券商研报"
    assert reports[0].symbols == ["002299.SZ"]
    assert "[太平洋·买入]" in reports[0].title
    assert reports[1].themes == ["通信设备"]

    all_recs, stats = collect_public_feeds(
        "2026-12-09", include_announcements=False, include_overseas=False
    )
    assert len(all_recs) == 5
    assert stats["reports"] == 2
    assert set(stats["sources_ok"]) == {"新浪财经7x24", "同花顺快讯", "券商研报"}
    reset_source_cooldowns()


def test_batch1_public_wires_degrade_safely_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_source_cooldowns()
    transport = httpx.MockTransport(lambda _req: httpx.Response(500, text="err"))
    real_client = httpx.Client

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    assert fetch_sina_live_flash("2026-12-09") == []
    assert fetch_ths_stock_flash("2026-12-09") == []
    assert fetch_eastmoney_reports("2026-12-09") == []
    reset_source_cooldowns()

"""A private historical fixture for the three review entry points. No realtime events."""

import json
import re
from contextlib import contextmanager
from datetime import datetime, time

from desk import Desk
from market_sample import DAY, LABEL
from playwright.sync_api import expect


@contextmanager
def close_records(db):
    from app.domains.strategy.tracking import COMPARISON, RULESET

    assert db.fetch_scalar("SELECT COUNT(*) FROM strategy_close_archive") == 0
    days = db.fetchall_tuples("SELECT trade_date FROM market_pulse_daily ORDER BY trade_date DESC LIMIT 11")
    for i, (day,) in enumerate(days):
        rows = db.fetchall_tuples(
            "SELECT symbol,name,close/prev_close FROM screener_daily_snapshot WHERE trade_date=?", [day]
        )
        stocks = {s: [name, factor] for s, name, factor in rows if i or s != "600613.SH"}
        signals = {
            "vol_breakout": ["600410.SH", "600610.SH", "600611.SH"],
            "first_board": ["600411.SH", "600410.SH", "600412.SH"],
            "weak_to_strong": ["600613.SH"] if i else [],
            "hotmoney_resonance": [],
            "r03_leader_relay": [],
            "sector_resonance_trend": ["600413.SH", "600614.SH"],
        }
        picks = {
            key: [dict(symbol=s, name=stocks[s][0], signal_tag="核对当时成交额与均线") for s in pool]
            for key, pool in signals.items()
        }
        picks[COMPARISON] = stocks
        versions = {
            key: dict(
                version_tag="v1.0",
                version_id=key + "@v1.0",
                stage_blocked=key == "r03_leader_relay",
                guard={"level": "reduce" if key == "weak_to_strong" else "pending"},
            )
            for key in signals
        }
        data = dict(
            stage="start",
            temp=30,
            signals=signals,
            versions=versions,
            shadows={},
            changes={s: v[1] for s, v in stocks.items()},
        )
        db.execute(
            "INSERT INTO strategy_close_archive(trade_date,ruleset,picks,payload,published_at) VALUES (?,?,?,?,?)",
            [
                day,
                RULESET,
                json.dumps(picks, ensure_ascii=False),
                json.dumps(data),
                datetime.combine(day, time(7, 12)),
            ],
        )
    try:
        yield
    finally:
        for (day,) in days:
            db.execute("DELETE FROM strategy_close_archive WHERE trade_date=? AND ruleset=?", [day, RULESET])


def signals(d: Desk):
    d.register()
    p = d.page
    link = "/review?tab=signals&day=" + DAY
    log = p.get_by_role("region", name="信号复盘")
    p.add_locator_handler(log.get_by_role("button", name="原始收盘留档", pressed=False), lambda button: button.click())
    d.go(link)
    d.see("没有可核验的信号留档", log)
    with close_records(d.db):
        d.btn("刷新信号留档", log).click()
        d.see("60.0%", log)
        d.see("30.0%", log)
        d.see("2026-12-03", log)
        bars = log.get_by_role("group", name="按涨跌幅筛选入选股")
        bars.get_by_role("button", name=re.compile("涨幅 ≥ 10% · 入选 2 只")).click()
        d.see("清除涨跌筛选", log)
        rows = log.get_by_role("group", name="信号明细").get_by_role("button")
        expect(rows).to_have_count(2)
        expect(log.get_by_text("夏风甲号")).to_have_count(0)
        d.btn("清除涨跌筛选", log).click()
        expect(rows).to_have_count(6)
        d.click(LABEL, log)
        d.see("核对当时成交额与均线", log)
        d.intact()
        log.get_by_role("link", name="核对信号日").click()
        p.locator('[data-research-day="2026-12-03"]').wait_for()
        d.see(LABEL)
        d.go(link)
        log.get_by_role("button", name=re.compile("^缺档")).click()
        d.click("夏风丁号", log)
        d.see("起缺少连续收盘依据", log)
        p.set_viewport_size({"width": 390, "height": 844})
        expect(bars).to_be_visible()
        d.btn("收起分布").click()
        expect(bars).to_be_hidden()
        d.btn("查看涨跌分布").click()
        expect(bars).to_be_visible()
        log.get_by_role("button", name=re.compile("^漏选对照")).click()
        d.see("星桥丁号", log)
        expect(log.get_by_text(LABEL, exact=True)).to_have_count(0)
        d.intact()
        log.get_by_role("group", name="按策略筛选").get_by_role("button", name=re.compile("温和放量启动|vol_breakout")).click()
        d.see("33.3%", log)
        log.get_by_role("group", name="达标条件").get_by_role("button", name="涨幅 ≥ 5%").click()
        d.see("50.0%", log)
        d.btn("趋势 · 10 日", log).click()
        d.see("2026-11-20", log)
        d.see("星桥丁号", log)
        d.btn("当日入选", log).click()
        d.see("星桥丁号", log)
        expect(log.get_by_text("入选达标率")).to_have_count(0)
        d.intact()
        d.btn("其他复盘入口").click()
        d.dialog.get_by_role("link", name="个人复盘").click()
        expect(p.get_by_label("复盘日期", exact=True)).to_have_value(DAY)
        d.click("当日依据")
        p.get_by_role("link", name="查看信号复盘").click()
        d.see("信号日", log)
        d.intact()
    assert not d.db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal WHERE user_id=?", [d.owner])

"""One confirmed plan shared by research, core monitoring and the trading journal."""

import json
import re

from desk import Desk
from playwright.sync_api import expect


def shared_plan(d: Desk):
    d.register()
    p = d.page
    owner = d.owner
    d.db.execute(
        """INSERT INTO user_research_pool
        (pool_id,user_id,symbol,name,ai_summary_json,strike_low,strike_high,target_price,stop_price)
        VALUES ('first',?,'600410.SH','星桥样本','{"why_watch":"核对样本成交","trade_date":"2026-12-04"}',11,12,16,10)""",
        [owner],
    )
    slots = json.dumps(
        [
            {
                "slot_idx": 0,
                "symbol": "600410.SH",
                "name": "星桥样本",
                "trig": 13,
                "target": 15,
                "stop": 11,
                "planned_pct": 5,
                "note": "回落后观察",
                "locked_at": "2026-12-02T01:01:00Z",
            }
        ]
    )
    d.db.execute(
        """INSERT INTO user_risk_book (user_id,slots_json,trade_logs_json)
          VALUES (?, ?, '[]') ON CONFLICT(user_id) DO UPDATE SET slots_json=excluded.slots_json""",
        [owner, slots],
    )

    def pool():
        d.go("/screener?pool=check")
        d.btn("展开星桥样本预案详情").click()

    def watch():
        d.go("/review?tab=ledger")
        p.get_by_text("查看旧版五格计划与行为记录（兼容入口）", exact=True).click()
        p.get_by_role("button", name=re.compile("核心计划")).click()

    pool()
    d.btn("制定预案").click()
    expect(d.dialog.get_by_role("checkbox", name=re.compile("共用这份预案"))).to_be_checked()
    d.dialog.get_by_placeholder("为什么关注这只股票？").fill("在成交放大后核对需求")
    d.dialog.get_by_placeholder("写下可核实的反证或失效条件").fill("需求已落空")
    d.dialog.get_by_label("核验条件 1").fill("成交是否放大")
    d.dialog.get_by_placeholder("条件满足后如何处理？").fill("重新核对跟踪资料")
    d.btn("核对预案").click()
    d.btn("确认保存预案").click()
    d.dialog.wait_for(state="hidden")
    d.see("共用预案 · 第 1 条")
    watch()
    d.see("12-04 收盘")
    d.btn("关联已有预案").click()
    d.dialog.get_by_role("radio").first.click()
    expect(d.dialog.get_by_role("checkbox")).to_have_count(2)
    expect(d.dialog.get_by_role("checkbox").nth(1)).to_be_checked()
    d.btn("确认共用").click()
    d.dialog.wait_for(state="hidden")
    d.see("共用预案 · 第 1 条")
    other = d.context.new_page()
    other.goto(d.web + "/screener?pool=check", wait_until="domcontentloaded")
    other.get_by_role("button", name="展开星桥样本预案详情").click()
    expect(other.get_by_text("共用预案 · 第 1 条", exact=True).first).to_be_visible()
    d.btn("修改预案").click()
    d.dialog.get_by_placeholder("为什么关注这只股票？").fill("核对新增的需求依据")
    d.dialog.get_by_label("观察上沿", exact=True).fill("12.51")
    d.btn("核对预案").click()
    d.btn("确认保存预案").click()
    d.dialog.wait_for(state="hidden")
    d.see("共用预案 · 第 3 条")
    d.see("核对新增的需求依据")
    expect(other.get_by_text("共用预案 · 第 3 条", exact=True).first).to_be_visible()
    expect(other.get_by_text("核对新增的需求依据", exact=True).first).to_be_visible()
    href = other.get_by_role("link", name="记成交").first.get_attribute("href")
    assert href and href == p.get_by_role("link", name="记成交", exact=True).first.get_attribute("href")
    assert "version=" in href and "plan=" in href
    d.intact()
    d.go(href)
    expect(p.get_by_label("关联交易预案")).to_have_value(re.compile("^book:"))
    expect(p.get_by_label("成交价（元）")).to_have_value("")
    expect(p.get_by_label("数量（股）")).to_have_value("")
    d.go("/trade?tab=plans")
    d.btn("共用入口").click()
    d.dialog.get_by_role("checkbox", name=re.compile("核心计划")).uncheck()
    d.dialog.get_by_role("checkbox", name=re.compile("待买预案")).uncheck()
    d.btn("确认解除").click()
    d.dialog.wait_for(state="hidden")
    expect(other.get_by_text("共用预案 · 第 3 条", exact=True)).to_have_count(0)
    expect(p.get_by_role("button", name="从这里制定")).to_have_count(2)
    d.btn("版本记录").click()
    d.see("已解除全部入口")
    d.intact()
    other.close()
    assert not d.db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal WHERE user_id=?", [owner])

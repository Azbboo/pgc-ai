"""Only isolated historical fixtures. The acceptance runner cannot submit orders."""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from desk import Desk
from market_sample import DAY, STOCK
from playwright.sync_api import expect
from research import PEER, THESIS, write_note
from selects import choose_option

CN = ZoneInfo("Asia/Shanghai")


class DecisionTime(datetime):
    @classmethod
    def now(cls, tz=None):
        moment = datetime.fromisoformat(DAY + "T09:05:00").replace(tzinfo=CN)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)


class ReminderTime(DecisionTime):
    @classmethod
    def now(cls, tz=None):
        return super().now(tz).replace(minute=6)


def plan(d: Desk, quote_day: str):
    write_note(d, quote_day=quote_day)
    d.go("/trade?tab=plan")
    search = d.page.get_by_label("搜索股票加入今日预案")
    search.fill(PEER[:6])
    d.page.get_by_role("option").filter(has_text=PEER[:6]).first.click()
    d.btn("升级正式预案").click()
    d.dialog.get_by_placeholder("为什么关注这只股票？").fill(THESIS)
    d.dialog.get_by_placeholder("写下可核实的反证或失效条件").fill("量价方向分歧")
    d.dialog.get_by_label("核验条件 1").fill("核对当日成交记录")
    d.dialog.get_by_placeholder("条件满足后如何处理？").fill("重新核对跟踪资料")
    for key, value in zip(
        ["观察下沿", "观察上沿", "防守价", "目标价"], ["14.00", "15.00", "13.00", "17.00"], strict=True
    ):
        d.dialog.get_by_label(key, exact=True).fill(value)
    d.btn("核对预案").click()
    d.btn("确认保存预案").click()
    d.dialog.wait_for(state="hidden")


def add_alert(d: Desk):
    d.go("/trade?tab=plan")
    d.btn("到价提醒").click()
    d.dialog.get_by_role("button", name="观察上沿").click()
    d.btn("确认添加提醒").click()
    d.dialog.wait_for(state="hidden")


def historical_pass(d: Desk):
    from app.infra.redis_client import RedisRuntime
    from worker import rule_evaluator

    # In-process batch, no transport. Do not publish this fixture on a market channel.
    clock = datetime.fromisoformat(DAY + "T14:55:00").replace(tzinfo=CN)
    rt = RedisRuntime("")
    run = rule_evaluator.evaluate_all_active_rules_from_latest_snapshot
    with (
        patch.object(rule_evaluator, "get_redis_runtime", return_value=rt),
        patch.object(rt, "publish_event") as push,
    ):
        assert run(d.db, now_cn=clock)["alerts_triggered"] == 0
        rt.set_json(
            "pgc:screener:last_sync:" + DAY,
            {
                "trade_date": DAY,
                "ts": clock.timestamp(),
                "is_closed_final": False,
                "verified_symbols": [PEER],
            },
        )
        assert run(d.db, now_cn=clock)["alerts_triggered"] == 1
        assert run(d.db, now_cn=clock)["alerts_triggered"] == 0
        assert push.call_count == 1


def triggered(d: Desk):
    from timeline import pending, prepare, session

    d.register()
    with session(d) as move, pending(d):
        move("09:05")
        prepare(d, remind=True)
        move("14:55")

    def count():
        return d.db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal WHERE user_id=?", [d.owner])

    assert count() == 0
    d.page.close()
    historical_pass(d)
    assert count() == 0
    d.open()
    d.page.clock.set_fixed_time(datetime.fromisoformat(DAY + "T15:01:00").replace(tzinfo=CN))
    d.go("/trade?tab=plan")
    d.btn("消息中心").click()
    d.dialog.get_by_text("触发时情景", exact=False).first.click()
    d.btn("核验").click()
    d.see("核对当日成交记录", d.dialog)
    d.btn("符合", d.dialog).click()
    d.btn("到价且收到", d.dialog).click()
    d.btn("确认核验", d.dialog).click()
    d.dialog.wait_for(state="hidden")
    assert count() == 0

    d.page.get_by_role("link", name="关联记账", exact=True).click()
    form = d.page.locator("#trade-composer")
    when = form.locator("input[type='datetime-local']")
    when.fill(DAY + "T14:59")
    price = form.locator("input[type=number]").first
    quantity = form.locator("input[type=number]").nth(1)
    expect(price).to_have_value("")
    expect(quantity).to_have_value("")
    price.fill("15.43")
    quantity.fill("100")
    d.btn("核对并记账").click()
    d.see(THESIS, form)
    assert count() == 0
    d.btn("确认真实成交").click()
    d.see("真实成交已记录")
    assert count() == 1
    row = d.db.fetchone_dict("SELECT account,payload FROM user_trade_journal WHERE user_id=?", [d.owner])
    assert row and row["account"] == "actual"
    event = json.loads(row["payload"])
    assert event["quantity"] == 100 and event["symbol"] == PEER and float(event["price"]) == 15.43
    assert event["plan_version"] and event["plan_version"] == event["plan_snapshot"]["version"]
    d.page.get_by_role("tab", name="持仓").click()
    d.see("星桥乙号")
    d.intact()
    d.page.get_by_role("tab", name="统计与复盘").click()
    d.btn("历史档案").click()
    d.btn("本轮时间线").click()
    trail = d.page.get_by_role("region", name="本轮时间线")
    d.see("开仓前", trail)
    d.see("确认计划", trail)
    d.see("事前计划", trail)
    d.intact()
    decision_history(d)


def decision_history(d: Desk):
    import re

    p = d.page

    def jump(title):
        p.get_by_role("link", name=title, exact=True).first.click()

    p.get_by_role("tab", name="成交").click()
    d.btn("复盘与更正").click()
    note = p.get_by_placeholder("哪些判断得到验证？有什么值得再次检查？")
    note.fill("核对后保留原始判断")
    d.btn("保存复盘").click()
    d.see("核对后保留原始判断")
    jump("决策记录")
    log = p.get_by_role("region", name="我的决策记录")
    d.see("记录趋势判断", log)
    d.see("核验情景", log)
    d.see("登记成交", log)
    d.see("逐笔复盘", log)
    d.click("核验情景", log)
    d.see("核对当日成交记录", log)
    d.intact()
    d.click("登记成交", log)
    d.see("记账时的计划", log)
    jump("回到这笔成交")
    expect(note).to_have_value("核对后保留原始判断")
    jump("决策记录")
    d.click("记录趋势判断", log)
    jump("查看个人档案")
    d.see("已定位到这份档案")
    d.see("量价方向分歧")
    d.go("/research?symbol=" + PEER + "&cutoff=1&day=" + DAY)
    d.btn("当时的决策").click()
    d.see("记录趋势判断", log)
    d.see("保存预案", log)
    expect(log.get_by_text("核对后保留原始判断")).to_have_count(0)
    expect(log.get_by_text("登记成交")).to_have_count(0)
    chart = p.get_by_role("group", name=re.compile("星桥乙号历史日线"))
    chart.click(position={"x": 190, "y": 110})
    d.see("截至所选收盘日，还没有可核对的记录", log)
    expect(log.get_by_text("保存预案")).to_have_count(0)
    d.btn("回到截止日").click()
    d.see("保存预案", log)
    d.intact()
    p.set_viewport_size({"width": 390, "height": 844})
    d.go("/research?decisions=1&symbol=" + PEER)
    d.click("逐笔复盘", log)
    d.see("核对后保留原始判断", log)
    d.intact()
    log.get_by_role("button", name=re.compile("^预案")).click()
    d.see("核验情景", log)
    expect(log.get_by_text("登记成交")).to_have_count(0)
    d.click("核验情景", log)
    jump("查看当前计划")
    d.see("已定位到 星桥乙号")
    d.intact()


def manual(d: Desk):
    def tab(label):
        if label in {"档案", "风险"}:
            d.page.get_by_role("tab", name="统计与复盘").click()
            d.btn("历史档案" if label == "档案" else "风险体检").click()
        else:
            d.page.get_by_role("tab", name=label).click()

    d.register()
    d.go("/trade?tab=fills")
    form = d.page.locator("#trade-composer")
    form.locator("input[type=search]").fill(STOCK[:6])
    form.get_by_role("option", name="星桥样本").first.click()
    form.locator("input[type='datetime-local']").fill(DAY + "T09:45")
    form.locator("input[type=number]").nth(0).fill("13.00")
    form.locator("input[type=number]").nth(1).fill("300")
    form.get_by_placeholder("可选，记录当时的想法").fill("跟踪首次成交判断")
    d.btn("核对并记账").click()
    d.btn("确认真实成交").click()
    d.see("真实成交已记录")
    tab("风险")
    d.see("跟踪首次成交判断")
    d.btn("复核最近一笔").click()
    choose_option(d.page.get_by_label("原判断是否成立"), "changed")
    d.page.get_by_placeholder("哪些判断得到验证？有什么值得再次检查？").fill("原依据需要核查")
    d.btn("保存复盘").click()
    d.see("复盘已保存")
    tab("风险")
    d.see("自评 · 依据有变")
    d.see("原依据需要核查")
    tab("档案")
    d.see("跟踪首次成交判断")
    d.see("原依据需要核查")
    d.intact()
    d.btn("模拟组合", d.page.get_by_role("group", name="交易账户")).click()
    tab("持仓")
    d.see("暂无持仓记录")


def holding_trail(d: Desk):
    from app.domains.monitor.history import AlertAction, handle_alerts
    from app.domains.review.personal_trades import ChangeRequest, load_journal
    from timeline import pending, prepare, session

    d.register()
    with session(d) as move, pending(d):
        move("09:05")
        prepare(d, remind=True)
        move("14:55")
    d.page.close()
    historical_pass(d)
    d.open()
    owner = d.owner
    alert_id = d.db.fetch_scalar("SELECT event_id FROM user_alert_history WHERE user_id=?", [owner])
    handle_alerts(d.db, owner, AlertAction(market="CN_A", action="useful", event_ids=[alert_id]))
    plans = load_journal(d.db, owner, "actual")["plans"]
    original = next(plan for plan in plans if plan.get("book") and plan["symbol"] == PEER)

    fill = dict(kind="fill", symbol=PEER, name="星桥乙号", side="buy", quantity=100, price=14.9)
    # The three journal rows bracket a dated observation. An unrelated item provides context.
    d.db.execute(
        """INSERT INTO intel_raw_items(item_id,title,trade_date,symbols_json,content_hash,category)
       VALUES ('trial','同期公告核对',?,'["600411"]','trial','NOTICE')""",
        [DAY],
    )
    d.db.execute(
        """INSERT INTO intel_release_times VALUES
       ('trial','trial',?,?)""",
        [DAY + " 05:00:00", DAY + " 05:50:00"],
    )
    for rev, event in enumerate(
        (
            dict(
                fill,
                at=DAY + "T10:12",
                plan=original["id"],
                plan_version=original["version"],
                reason="跟踪原判断",
            ),
            dict(fill, at=DAY + "T11:09", price=14.75),
            dict(fill, at=DAY + "T14:58", side="sell", price=15.44, quantity=200),
            dict(
                kind="review", seq=3, note="核对原有依据", discipline="adapted", lesson="先复查公告再看量价"
            ),
        )
    ):
        body = ChangeRequest(account="actual", book_id="main", revision=rev, event=event)
        load_journal(d.db, owner, "actual", body)
    p = d.page
    for width in (1440, 390):
        p.set_viewport_size({"width": width, "height": 880})
        d.go("/trade?tab=history")
        d.btn("本轮时间线").click()
        line = p.get_by_role("region", name="本轮时间线")
        for label in [
            "开仓前",
            "量价方向分歧",
            "持仓期间",
            "事前计划",
            "同期公告核对",
            "卖出清仓",
            "平仓后",
            "标记有用",
            "核对原有依据",
            "先复查公告再看量价",
        ]:
            d.see(label, line)
        assert line.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        line.get_by_label("只看直接关联").check()
        expect(line.get_by_text("同期公告核对")).to_have_count(0)
        d.see("成交后持有 200 股", line)
        d.see("标记有用", line)
        d.intact()
        if width == 1440:
            d.btn("成交明细").click()
            d.see("记账时计划")
        else:
            line.get_by_role("button", name="逐笔复盘").last.click()
            expect(p.get_by_role("textbox", name="个人复盘")).to_have_value("核对原有依据")
            d.intact()

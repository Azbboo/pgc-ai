"""A dated quote, the member's own note, a worker pass and the follow-up draft."""

from __future__ import annotations

import secrets

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect
from selects import choose_option

PEER = "600411.SH"
TITLE = "观察复核记录"
THESIS = "核对成交与均线变化"


def write_note(d: Desk, title=TITLE, thesis=THESIS, period="趋势", quote_day=DAY):
    # Quick stock notes on `/` replace the retired heavy `/research` workspace.
    del title, period, quote_day
    d.go("/?symbol=" + PEER)
    toggle = d.page.get_by_role("button", name="个股便签", exact=False).first
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
    d.page.get_by_label("个股快捷便签内容").fill(thesis)
    d.page.get_by_label("失效条件（可选）").fill("量价方向分歧")
    d.btn("记一条").click()
    d.see("量价方向分歧")
    return thesis


def archive(d: Desk):
    d.register()
    page = d.page
    page.get_by_role("tab", name="主线", exact=True).wait_for()
    page.keyboard.press("Control+k")
    page.locator('input[aria-label="搜索股票或功能"]').fill(PEER[:6])
    d.see("星桥乙号", page.locator("#palette-results"))
    page.keyboard.press("Enter")
    d.see("星桥乙号")
    page.locator('nav[aria-label="交易日作战导航"] a[href="/research"]').click()
    expect(page.locator("h1").first).to_have_text("星桥乙号")
    quote = write_note(d)
    page.reload()
    d.btn("个人档案").click()
    d.see(TITLE)
    d.click("查看原始依据")
    d.see(quote)
    d.intact()


def follow(d: Desk):
    from worker.research_checks import evaluate_research_tracking

    password = secrets.token_urlsafe(20)
    d.register(password=password)
    d.go("/research?symbol=" + PEER)
    write_note(d)
    d.btn("开始跟踪").click()
    d.btn("停止跟踪").wait_for()
    d.go("/research?symbol=" + PEER)
    write_note(d, "另一份短期观察", "不要带到趋势任务", "短线")
    d.btn("开始跟踪").click()
    d.btn("停止跟踪").wait_for()
    d.btn("全部", d.page.get_by_role("group", name="筛选研究周期")).click()
    expect(d.page.get_by_role("button", name="停止跟踪", exact=True)).to_have_count(2)
    d.page.close()
    result = evaluate_research_tracking(d.db)
    assert result["updated"] == 2 and result["as_of"] == DAY
    assert evaluate_research_tracking(d.db)["updated"] == 0
    d.open()
    d.go("/")
    d.btn("消息中心").click()
    updates = d.dialog.get_by_role("link").filter(has_text=TITLE)
    expect(updates).to_have_count(1)
    expect(updates).to_contain_text(DAY)
    updates.click()
    d.see("消息中的判断")
    d.see(TITLE)
    expect(d.page.get_by_role("button", name="向副驾驶追问")).to_have_count(1)
    d.btn("消息中心").click()
    d.see("另一份短期观察", d.dialog)
    expect(d.dialog.get_by_role("link").filter(has_text=TITLE)).to_have_count(0)
    d.btn("关闭消息中心").click()
    d.btn("向副驾驶追问").click()
    d.btn("确认提问").wait_for()
    for text in [THESIS, DAY, "量价方向分歧"]:
        d.see(text)
    d.btn("放弃提问").click()
    d.intact()

    # A fresh browser sees only the remaining observation. Re-reading an earlier
    # window cannot clear the next close. The latter case has a service test.
    with Desk(d.browser, d.web, d.db, d.admin, mobile=True) as phone:
        phone.login(d.username, password)
        phone.btn("消息中心").click()
        phone.see("另一份短期观察", phone.dialog)
        expect(phone.dialog.get_by_role("link").filter(has_text=TITLE)).to_have_count(0)
        phone.btn("标记这 1 条已读").click()
        expect(phone.dialog.get_by_text("另一份短期观察", exact=True)).to_have_count(0)
        phone.intact()
    d.page.reload()
    with d.page.expect_response(
        lambda r: "/user/research-notes/updates" in r.url and "count_only" not in r.url
    ) as updates_response:
        d.btn("消息中心").click()
    assert updates_response.value.json() == {"items": [], "total": 0}
    expect(d.dialog.get_by_role("region", name="研究任务更新")).to_have_count(0)


def touch_queue(d: Desk):
    from datetime import timedelta

    from app.domains.market.sessions import domestic_day, now_cn

    d.register()
    d.go("/research?symbol=" + PEER)
    d.btn("深入研究").click()
    d.btn("核对范围与费用").wait_for()
    expect(d.btn("任务列表")).to_have_attribute("aria-expanded", "false")
    now = now_cn().date()
    opening = domestic_day(now - timedelta(days=1))
    close = bool(opening and opening < now + timedelta(days=10))
    choose_option(d.page.get_by_label("检查频率"), "close" if close else "daily")
    d.btn("核对范围与费用").click()
    if close:
        d.see("首次可核验")
        d.see("顺延")
    d.intact()
    d.btn("确认并启动研究").click()
    d.btn("暂停").wait_for()
    d.btn("任务列表").click()
    d.see("按最近更新排列")
    d.btn("任务列表").click()
    d.btn("暂停").click()
    d.btn("确认暂停").click()
    d.page.get_by_text("已暂停", exact=False).first.wait_for()
    d.page.reload()
    d.btn("恢复").click()
    d.btn("确认恢复").click()
    d.btn("暂停").wait_for()
    d.intact()


def event_window(d: Desk):
    """First seen after close shifts the anchor. Cutback, task setup and reload keep it."""
    d.register()
    page = d.page
    try:
        for key, day, seen, title in [
            ("evpost", "2026-11-26", "07:01", "盘后披露"),
            ("evearly", "2026-12-02", "06:59", "后续进展"),
        ]:
            d.db.execute(
                """INSERT INTO intel_raw_items
                   (item_id,trade_date,title,source_name,content_hash,symbols_json)
                   VALUES(?,?,?,'资料来源','same','["600410.SH"]')""",
                [key, day, title],
            )
            d.db.execute(
                "INSERT INTO intel_release_times VALUES(?,'same',?,?)",
                [key, day + " 06:00:00", day + " " + seen + ":00"],
            )
        d.go("/research?symbol=600410.SH&day=2026-12-04&cutoff=1")
        d.btn("事件与价格").click()
        d.see("后续进展")
        early = page.locator("article").filter(has_text="盘后披露")
        expect(early).to_contain_text("2026-11-26 15:01")
        expect(early).to_contain_text("2026-11-27")
        early.get_by_role("button").first.click()
        reset = d.btn("截至 2026-11-27 收盘")
        expect(reset).to_be_visible()
        expect(page.get_by_role("link", name="当日回放")).to_have_attribute(
            "href", "/replay?focus=600410.SH&day=2026-11-27&cutoff=1"
        )
        expect(early.get_by_text("待观察", exact=True)).to_have_count(3)
        expect(page.get_by_text("后续进展")).to_have_count(0)
        d.btn("研究当日").click()
        expect(page.get_by_label("截止日", exact=True)).to_have_value("2026-11-27")
        d.intact()
        page.get_by_role("link", name="返回原处", exact=True).click()
        expect(reset).to_be_visible()
        if not d.mobile:
            expect(d.btn("结束回看并返回最新交易日")).to_contain_text("11-27")
        expect(early.get_by_text("待观察", exact=True)).to_have_count(3)
        d.btn("返回价格核对").click()
        d.see("回到截止日")
        page.reload(wait_until="domcontentloaded")
        d.see("回到截止日")
        d.btn("事件与价格").click()
        reset.click()
        d.see("后续进展")
        d.intact()
    finally:
        for table in ("intel_release_times", "intel_raw_items"):
            d.db.execute(f"DELETE FROM {table} WHERE item_id IN ('evpost','evearly')")


def cycles(d: Desk):
    """Two drafts, independent member default, a cross-stock deep link and a bounded challenge."""
    d.register()
    p = d.page
    d.go("/research?symbol=" + PEER)
    period = p.get_by_role("group", name="研究周期", exact=True)
    d.btn("短线", period).click()
    d.btn("设为常用").click()
    d.see("已更新个人研究偏好")
    p.locator('[name="title"]').fill("短线单独跟踪")
    d.btn("趋势", period).click()
    expect(p.locator('[name="title"]')).to_have_value("")
    p.locator('[name="opposing"]').fill("反证齐全" + "反" * 1992)
    write_note(d, thesis="先看趋势" + "判断" * 997)
    d.btn("写笔记").click()
    d.btn("短线", period).click()
    expect(p.locator('[name="title"]')).to_have_value("短线单独跟踪")
    write_note(d, title="短线单独跟踪", thesis="核对盘中承接", period="短线")
    d.go("/research?symbol=600410.SH")
    expect(d.btn("短线", period)).to_have_attribute("aria-pressed", "true")
    d.btn("个人档案").click()
    d.btn("只看 600410").click()
    note = p.locator("article").filter(has_text=TITLE)
    d.see("短线单独跟踪")
    find = p.get_by_label("搜索个人档案")
    find.fill("星桥乙号 先看趋势")
    expect(p.locator("article").filter(has_text="短线单独跟踪")).to_have_count(0)
    d.btn("展开判断", note).click()
    d.btn("收起判断", note).click()
    assert "先看趋势" not in p.url
    find.clear()
    d.btn("600411 ↗", note).click()
    d.see("星桥乙号")
    expect(d.btn("趋势", period)).to_have_attribute("aria-pressed", "true")
    p.reload(wait_until="domcontentloaded")
    d.see("星桥乙号")
    expect(d.btn("趋势", period)).to_have_attribute("aria-pressed", "true")
    p.go_back(wait_until="domcontentloaded")
    d.see("星桥样本")
    d.btn("挑战判断", note).click()
    d.see("已节选")
    text = p.get_by_label("引用片段", exact=False).input_value()
    assert len(text) <= 2000
    assert all(part in text for part in ("先看趋势", "反证齐全", "量价方向分歧", DAY))
    expect(p.get_by_role("checkbox", name="优先挑战我的判断")).to_be_checked()
    d.intact()
    p.get_by_role("link", name="返回原处", exact=True).click()
    d.btn("修订与对照", note).click()
    d.btn("修订判断", d.dialog).click()
    choose_option(d.dialog.get_by_label("我的判断状态"), "diverged")
    d.dialog.get_by_label("为什么修订").fill("同业样本发生分歧")
    d.dialog.get_by_label("已知反证").fill("重新核验同业")
    d.btn("核对变更", d.dialog).click()
    d.see("重新核验同业", d.dialog)
    d.btn("确认保存第 2 版", d.dialog).click()
    d.see("第 2 版", note)
    d.see("出现分歧", note)
    d.btn("修订与对照", note).click()
    d.see("第 1 版到当前版", d.dialog)
    d.see("重新核验同业", d.dialog)
    d.btn("恢复第 1 版…", d.dialog).click()
    d.btn("核对变更", d.dialog).click()
    d.btn("确认保存第 3 版", d.dialog).click()
    d.see("第 3 版", note)
    d.see("新发现", note)
    d.see("反证齐全", note)
    choose_option(p.get_by_label("按判断状态筛选"), "diverged")
    d.see("当前筛选下暂无记录")
    d.btn("清除筛选").click()
    d.see("短线单独跟踪")
    d.see("反证齐全", note)
    d.intact()

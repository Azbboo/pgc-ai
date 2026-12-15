"""Preserve the original chart window and a locked question across workspace switches."""

import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect
from selects import choose_option

RANGE = {"起点": "2026-11-27", "终点": "2026-12-03"}
QUESTION = "对照原判断，列出有哪些反证"


def assert_range(d: Desk):
    d.see("星桥样本", d.page.get_by_label("行情图", exact=True))
    for tag, key in RANGE.items():
        expect(d.page.get_by_label("选区" + tag, exact=True)).to_have_attribute("data-select-value", key)


def handoff(d: Desk):
    p = d.page
    d.register()
    d.go("/?symbol=600410.SH")
    chart = p.get_by_label("行情图", exact=True)
    d.btn("历史区间", chart).wait_for()
    if d.btn("工具", chart).is_visible():
        d.btn("工具", chart).click()
    elif d.btn("更多图表工具", chart).is_visible():
        d.btn("更多图表工具", chart).click()
    d.btn("选区研究").click()
    for tag, key in RANGE.items():
        choose_option(p.get_by_label("选区" + tag, exact=True), key)
    d.btn("研究选区").click()
    d.btn("核对范围与费用").wait_for()
    start = p.get_by_label("起点（可选）")
    back = p.get_by_role("link", name="返回原处", exact=True).first
    expect(start).to_have_value(RANGE["起点"])
    expect(p.get_by_label("截止日", exact=True)).to_have_value(RANGE["终点"])
    expect(p.get_by_label("检查频率")).to_be_disabled()
    d.btn("核对范围与费用").click()
    d.btn("确认并启动研究").wait_for()
    d.intact()
    back.click()
    assert_range(d)
    d.btn("取消选区").click()

    if not d.btn("锁定个股").is_visible():
        p.get_by_role("tab", name="副驾驶", exact=True).first.click()
    d.btn("锁定个股").click()
    draft = p.get_by_label("向副驾驶提问")
    draft.fill(QUESTION)
    d.btn("搜索股票或功能").click()
    p.locator('input[aria-label="搜索股票或功能"]').fill("600411")
    d.see("星桥乙号", p.locator("#palette-results"))
    p.keyboard.press("Enter")
    d.see("星桥乙号", p.get_by_label("行情图", exact=True))
    expect(draft).to_have_value(QUESTION)
    d.btn("AI 精选").click()
    d.btn("核对范围与费用").wait_for()
    expect(p.get_by_label("研究问题")).to_have_value(QUESTION)
    expect(d.btn("解锁并调整对象").locator("..")).to_contain_text("600410")
    back.click()
    expect(draft).to_have_value(QUESTION)
    d.btn("恢复跟随").click()
    expect(draft).to_have_value("")

    d.btn("AI 精选").click()
    d.btn("核对范围与费用").wait_for()
    p.locator("aside").get_by_role("button", name=re.compile("看盘选区")).first.click()
    expect(start).to_have_value(RANGE["起点"])
    back.click()
    assert_range(d)
    d.intact()


def background(d: Desk):
    from app.domains.research import queue, workspace

    d.register()
    d.go("/research?symbol=600410.SH")
    d.btn("深入研究").click()
    d.btn("解锁并调整对象").click()
    d.btn("添加股票").click()
    d.page.get_by_label("添加研究股票").fill("600411")
    d.btn("星桥乙号 600411").click()
    d.page.get_by_label("研究问题").fill("对比两股的量价分歧")
    choose_option(d.page.get_by_label("检查频率"), "hourly")
    d.page.get_by_label("累计次数上限").fill("2")
    d.btn("核对范围与费用").click()
    d.btn("确认并启动研究").click()
    d.btn("暂停").wait_for()
    key = parse_qs(urlsplit(d.page.url).query)["job"][0]
    owner = d.owner
    d.page.close()

    # Advance only this worker's clock. Never pick up a different journey's pending job.
    row = workspace.get(d.db, owner, key)
    assert row["status"] == "queued" and row["authorized_cost"] == 0
    for i in range(2):
        moment = max(queue.utcnow(), row["scheduled_at"])
        with patch.object(queue, "utcnow", return_value=moment):
            claim = queue.claim(d.db, row, moment)
            assert claim and queue.execute(d.db, claim)
        row = workspace.get(d.db, owner, key)
        assert row["finished"] == i + 1
    assert row["status"] == "completed" and not queue.claim(d.db, row, row["scheduled_at"])

    d.open()
    p = d.page
    d.go("/")
    d.btn("消息中心").click()
    d.dialog.get_by_role("button").filter(has_text="研究报告 · 第 1 版").first.click()
    primary = p.get_by_label("报告", exact=True)
    expect(primary).to_have_attribute("data-select-value", "1")
    d.btn("版本对照").click()
    expect(p.get_by_label("对照", exact=True)).to_have_attribute("data-select-value", "2")
    expect(p.locator("article[data-research-symbols]")).to_have_count(2)
    d.intact()
    d.see("结论与反证未见变化")
    if d.mobile:
        d.btn("读第 2 版").click()
        expect(p.locator("article[data-research-symbols]:visible")).to_have_count(1)
        expect(p.locator("article[data-research-symbols]:visible")).to_contain_text("第 2 版")
        d.btn("读第 1 版").click()
    choose_option(primary, "2")
    expect(p.get_by_label("对照", exact=True)).to_have_attribute("data-select-value", "1")
    choose_option(primary, "1")
    expect(p.get_by_label("对照", exact=True)).to_have_attribute("data-select-value", "2")
    d.btn("结束对照").click()
    p.get_by_role("link", name=re.compile("星桥乙号 600411")).first.click()
    expect(p).to_have_url(re.compile("cutoff=1"))
    d.see("星桥乙号")
    d.see("研究报告第 1 版")
    assert parse_qs(urlsplit(p.url).query)["day"] == [DAY]
    p.get_by_role("link", name="返回来源", exact=True).click()
    expect(primary).to_have_attribute("data-select-value", "1")
    d.go("/agent?mode=study&job=" + key + "&version=9")
    d.see("未找到指定的报告版本")
    expect(p.locator("article[data-research-symbols]")).to_have_count(0)
    d.btn("查看最新报告").click()
    expect(primary).to_have_attribute("data-select-value", "2")
    p.get_by_role("button", name=re.compile("^执行记录")).click()
    d.btn("查看第 1 版").click()
    expect(primary).to_have_attribute("data-select-value", "1")
    d.btn("沿用当时证据").click()
    d.see("沿用原报告对象")
    expect(p.get_by_text("追问第 1 版 · 沿用证据", exact=True)).to_be_visible()
    expect(p.get_by_label("检查频率")).to_be_disabled()
    d.intact()

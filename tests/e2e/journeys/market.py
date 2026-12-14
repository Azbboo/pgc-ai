"""Mainline to plan, and separate points of the day."""

from desk import Desk
from market_sample import DAY, LABEL, SECTOR
from playwright.sync_api import expect


def comparison(d: Desk):
    d.register()
    page = d.page
    if d.mobile:
        d.click("股票列表")
    page.get_by_role("tab", name="主线", exact=True).click()
    d.click(SECTOR, page.locator("#stock-list"))
    page.get_by_role("link", name="走势与成分股").click()
    plan_from_comparison(d)


def plan_from_comparison(d: Desk):
    page = d.page
    rows = page.locator("#theme-stocks")
    d.btn("成交额", rows).click()
    for name in ("星桥乙号", LABEL):
        rows.get_by_label("对比" + name, exact=True).check()
    peers = rows.get_by_role("table", name="同板块个股对比")
    peers.get_by_role("link", name="研究" + LABEL).click()
    d.see("截至 " + DAY)
    page.get_by_role("link", name="最新研究").click()
    d.see("同板块 2 股对比")
    d.btn("加入交易计划").click()
    d.btn("查看交易计划").click()
    summary = page.locator("summary").filter(has_text="入选依据").first
    expect(summary).to_contain_text(DAY)
    page.reload()
    expect(summary).to_contain_text(SECTOR)
    summary.click()
    evidence = page.get_by_label("入选时的对比")
    d.see("星桥乙号", evidence)
    d.see(LABEL, evidence)
    assert evidence.inner_text().index("星桥乙号") < evidence.inner_text().index(LABEL)
    d.intact()
    page.get_by_role("link", name="回看当日板块").click()
    d.see("星桥乙号", peers)
    d.see(LABEL, peers)
    expect(rows.locator("th[aria-sort=descending]")).to_contain_text("成交额")
    d.intact()

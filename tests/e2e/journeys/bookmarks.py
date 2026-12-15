"""Verify bookmarked desk entries before and after the private workspace login."""

from urllib.parse import parse_qs, urlsplit

from desk import Desk
from market_sample import DAY, STOCK
from playwright.sync_api import expect


def bookmarks(d: Desk):
    p = d.page
    d.go("/us?symbol=nvda")
    p.get_by_placeholder("输入用户名").fill("journey_admin")
    p.get_by_placeholder("输入密码").fill(d.admin)
    d.btn("登录").click()
    p.wait_for_url(d.web + "/us/options?us=NVDA")
    expect(p.locator('button[aria-label^="O:NVDA"]').first).to_be_visible()
    d.go("/intel?symbol=" + STOCK)
    expect(p.get_by_role("tab", name="催化快讯")).to_have_attribute("aria-selected", "true")
    assert urlsplit(p.url).path == "/intel"
    assert parse_qs(urlsplit(p.url).query) == {"symbol": [STOCK]}
    d.go("/agent?mode=kol")
    p.wait_for_url(d.web + "/intel?tab=kol")
    expect(p.get_by_role("tab", name="选手热议")).to_have_attribute("aria-selected", "true")

    prior = "2026-12-03"
    d.go("/?view=review&day=" + prior + "&tab=signals")
    log = p.get_by_role("region", name="信号复盘")
    current = p.get_by_title("指数日期 " + DAY)
    for reload in (False, True):
        if reload:
            p.reload()
        expect(log).to_be_visible()
        expect(p.get_by_title("指数日期 " + prior)).to_be_visible()
        expect(current).to_have_count(0)
        expect(d.btn(prior + " · 返回日历")).to_be_visible()
        d.intact()
    d.btn("结束回看并返回最新交易日").click()
    expect(current).to_be_visible()
    expect(p.get_by_title("打开交易日历", exact=True)).to_be_visible()
    expect(log).to_be_visible()
    assert parse_qs(urlsplit(p.url).query) == {"tab": ["signals"]}
    d.go("/review?tab=signals&day=2026-01-01")
    d.see("所选日期为休市日", log)
    expect(p.locator('time[title^="指数日期"]')).to_have_count(0)
    d.btn("结束回看并返回最新交易日").click()
    expect(current).to_be_visible()
    d.intact()

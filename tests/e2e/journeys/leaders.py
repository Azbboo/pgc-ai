"""Full-board trend selection and a member's own archived discovery judgement."""

from contextlib import contextmanager
from datetime import datetime

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect
from selects import choose_option


@contextmanager
def publication(db):
    from app.domains.sector.archive import capture_close

    assert not db.fetch_scalar("SELECT count(*) FROM sector_close_archive")
    ids = {s for s, in db.fetchall_tuples("SELECT DISTINCT symbol FROM screener_daily_snapshot")}
    try:
        for day in ("2026-12-03", DAY):
            assert capture_close(db, datetime.fromisoformat(day + "T15:06:00+08:00"), ids)
        yield
    finally:
        db.execute("DELETE FROM sector_close_archive WHERE trade_date IN (?, ?)", ["2026-12-03", DAY])


def leaders(d: Desk):
    p = d.page
    route = "/theme?panel=detail&day=" + DAY + "&sector=CHECK0"
    memo = "条件待核，检查昨日进入阵容的股票"
    with publication(d.db):
        d.register()
        d.go(route)
        d.see("星桥材料")
        d.see("板块成分股")
        expect(p.get_by_placeholder("搜索题材或行业")).to_have_value("")
        assert p.get_by_text("夏风装备", exact=True).count() >= 2
        d.btn("市场风格").click()
        d.see("站上 20 日线", d.dialog)
        d.see("收盘归档", d.dialog)
        d.btn("流通市值").click()
        d.see("缺少前一日流通市值", d.dialog)
        d.btn("成交活跃度").click()
        p.evaluate("document.documentElement.dataset.fontLevel='large'")
        p.set_viewport_size({"width": 320, "height": 600})
        nav = p.locator("nav[aria-label='市场研究']>div").last
        for pane in (nav, d.dialog):
            assert pane.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        d.intact()
        area = d.dialog.get_by_role("group", name="选择风格对照日期")
        area.get_by_role("button").last.focus()
        p.keyboard.press("ArrowLeft")
        d.see("2026-12-03", d.dialog)
        d.btn("按此日看板块").click()
        p.set_viewport_size({"width": 1440, "height": 900})
        expect(p.get_by_title("指数日期 2026-12-03")).to_be_visible()
        d.go(route)
        d.see("星桥材料")
        d.btn("趋势").click()
        d.see("全板块 10 只可比")
        d.btn("板块复核").click()
        d.see("收盘归档", d.dialog)
        d.see("趋势核心变化", d.dialog)
        d.see("进入前五", d.dialog)
        d.btn("我的复核", d.dialog).click()
        choose_option(d.dialog.get_by_label("复核结论"), "miss")
        choose_option(d.dialog.get_by_label("复核原因"), "threshold")
        d.dialog.get_by_label("核对依据").fill(memo)
        d.btn("保存复核", d.dialog).click()
        d.see("已保存复核和当时依据")
        p.set_viewport_size({"width": 390, "height": 810})
        p.reload()
        d.btn("板块复核").click()
        d.btn("我的复核", d.dialog).click()
        d.see("漏判 · 条件未达", d.dialog)
        d.see(memo, d.dialog)
        d.click("核对当时依据", d.dialog)
        d.see("趋势核心变化", d.dialog)
        d.intact()
        with Desk(d.browser, d.web, d.db, d.admin) as other:
            other.register()
            other.go(route)
            other.btn("板块复核").click()
            other.btn("我的复核", other.dialog).click()
            other.see("尚无复核记录", other.dialog)
            expect(other.dialog.get_by_text(memo)).to_have_count(0)

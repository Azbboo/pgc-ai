"""A member can follow movements in two sectors, then revisit the chosen minute from a plan."""

from urllib.parse import parse_qs, urlsplit

from desk import Desk
from leaders import publication
from market import plan_from_comparison
from market_sample import DAY
from playwright.sync_api import expect


def seed(db):
    for stamp, pct in [("09:30", 0), ("09:31", 1), ("09:32", 2), ("11:30", 1), ("13:00", 1.5)]:
        db.execute(
            """INSERT INTO intraday_vwap_bars SELECT trade_date, symbol, ?,
               prev_close*(1+? / 100.0*(case when symbol<'600600.SH' then 1 else -1 end)),
               prev_close, 1,'journey'
               FROM screener_daily_snapshot WHERE trade_date=? AND NOT (?='09:32' AND symbol='600410.SH')""",
            [stamp, pct, DAY, stamp],
        )


def minutes(d: Desk):
    try:
        seed(d.db)
        with publication(d.db):
            review(d)
    finally:
        d.db.execute("DELETE FROM intraday_vwap_bars WHERE trade_date=? AND import_batch='journey'", [DAY])


def review(d: Desk):
    p = d.page
    d.register()
    d.go("/theme?panel=detail&day=" + DAY + "&sector=CHECK0")
    d.see("星桥材料")
    d.see("板块成分股")
    d.btn("多主线轮动对比").click()
    area = p.get_by_role("region", name="板块轮动对比")
    d.btn("当日分时", area).click()
    d.see("成分股等权", area)
    d.see("收盘归档", area)
    d.btn("强弱矩阵", area).click()
    table = area.get_by_role("table", name="板块分时强弱矩阵")
    d.see("9/10 只", table)
    d.btn("红盘占比", area).click()
    d.btn("星桥材料 09:31 红盘占比 100.0%", table).wait_for()
    d.btn("轮动线索", area).click()
    d.see("相邻一分钟", area)
    d.btn("09:31", area).click()
    locator = area.get_by_role("slider", name="选择分时时点")
    expect(locator).to_have_attribute("aria-valuetext", "09:31")
    locator.press("ArrowRight")
    expect(locator).to_have_attribute("aria-valuetext", "09:32")
    p.set_viewport_size({"width": 320, "height": 640})
    d.btn("强弱矩阵", area).click()
    d.see("9/10 只", table)
    assert area.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    d.btn("星桥材料 09:31 分时涨跌 +1.00%", table).click()
    detail = p.get_by_role("region", name="板块详情")
    slider = detail.get_by_role("slider", name="选择分时时点")
    expect(slider).to_have_attribute("aria-valuetext", "09:31")
    d.intact()
    p.set_viewport_size({"width": 1440, "height": 900})
    plan_from_comparison(d)
    params = parse_qs(urlsplit(p.url).query)
    assert params["horizon"] == ["intraday"] and params["at"] == ["09:31"]
    expect(slider).to_have_attribute("aria-valuetext", "09:31")

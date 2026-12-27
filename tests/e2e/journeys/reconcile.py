"""Reconcile a sample account without creating any trades, including cross-tab expiry."""

import re

from desk import Desk
from playwright.sync_api import expect
from selects import choose_option


def statement(d: Desk):
    d.register()
    p = d.page

    def open_record():
        d.btn("持仓对账").click()
        d.dialog.wait_for()

    def save():
        check()
        d.btn("预览变化").click()
        d.see("按时间重算")
        d.btn("确认对账").click()
        d.dialog.wait_for(state="hidden")

    def fields(at, **params):
        d.dialog.get_by_label("入账时间（北京时间）", exact=True).fill(at)
        for k, v in params.items():
            d.dialog.get_by_label(k, exact=True).fill(v)

    def select_stock():
        choose_option(d.dialog.get_by_label("选择股票", exact=True), value="600410.SH")

    def check():
        d.intact()
        assert d.dialog.evaluate("(el)=>el.scrollWidth<=el.clientWidth+1")

    d.go("/trade?tab=positions")
    open_record()
    d.dialog.get_by_role("combobox").first.fill("600410")
    d.dialog.get_by_role("option", name=re.compile("星桥样本")).first.click()
    fields("2026-11-01T08:30", 期初股数="100", **{"总成本（元）": "1223.50"})
    save()
    d.see("期初带入")
    open_record()
    d.btn("送转与拆并股").click()
    select_stock()
    fields("2026-11-02T08:00", 调整前股数="100", 调整后股数="200")
    save()
    d.see("6.1175")
    open_record()
    d.btn("分红与补扣").click()
    select_stock()
    fields("2026-11-03T18:00", **{"实收金额（元）": "27.60"})
    save()
    d.see("分红净额")
    d.see("27.60")
    p.get_by_role("tab", name="统计与复盘").click()
    d.btn("周期报告").click()
    choose_option(p.get_by_label("报告范围").first, "2026-11-01")
    d.see("本期分红净额")
    d.see("27.60")
    d.see("期间未记录成交")
    d.btn("能力画像").click()
    d.see("所选时段暂无完整买卖")
    d.btn("模拟组合").click()
    p.get_by_role("tab", name="持仓").click()
    d.see("暂无持仓记录")
    expect(p.get_by_text("期初带入", exact=False)).to_have_count(0)
    d.btn("真实记录").click()
    p.get_by_role("tab", name="持仓").click()
    open_record()
    d.btn("撤销", d.dialog).click()
    d.see("本次撤销")
    p.set_viewport_size({"width": 320, "height": 568})
    check()
    old = p
    d.open()
    p = d.page
    d.go("/trade?tab=positions")
    open_record()
    d.btn("撤销", d.dialog).click()
    d.btn("确认撤销", d.dialog).click()
    d.dialog.wait_for(state="hidden")
    expect(old.get_by_text("账本已变化，请返回重新核对。", exact=True)).to_be_visible()
    expect(old.get_by_role("button", name="确认撤销")).to_be_disabled()
    d.intact()
    old.close()
    assert not d.db.fetch_scalar(
        'SELECT count(*) FROM user_trade_journal WHERE user_id=? AND payload LIKE \'%"kind": "fill"%\'',
        [d.owner],
    )

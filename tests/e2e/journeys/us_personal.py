"""Q118/119. Reconcile personal equity and short options through partial exits, settlement and review."""

from desk import Desk
from playwright.sync_api import expect
from selects import choose_option


def personal(d: Desk):
    d.register()
    p = d.page
    p.set_viewport_size({"width": 320, "height": 568})
    d.go("/us/review?account=actual&symbol=NVDA")
    d.btn("记录开仓").tap()
    dlg = d.dialog

    def field(name):
        return dlg.locator(f'[name="{name}"]').first

    def fill(**values):
        for k, v in values.items():
            el = field(k)
            if el.get_attribute("type") == "hidden":
                choose_option(el.locator('xpath=preceding-sibling::button[@aria-haspopup="listbox"][1]'), v)
            else:
                el.fill(v)

    def commit(what):
        d.btn("预览变化").tap()
        button = d.btn("确认" + what, dlg)
        expect(button).to_be_visible()
        d.intact()
        changes = dlg.locator("dd").last
        assert changes.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        button.tap()
        expect(p.get_by_role("dialog")).to_have_count(0)

    expect(field("symbol")).to_have_value("NVDA")
    fill(
        strategy="发布日核对", at="2024-11-18T10:05:45", side0="long", quantity0="100", price0="145", fee0="2"
    )
    d.btn("添加一腿").tap()
    fill(
        occ1="O:NVDA241122C00150000",
        multiplier1="100",
        side1="short",
        quantity1="2",
        price1="3",
        fee1="1",
        iv1="40",
        spot="145",
        event="产品发布",
        note="最初判断保留",
    )
    d.btn("预览变化").tap()
    d.btn("返回修改").tap()
    expect(field("price1")).to_have_value("3")
    commit("记录开仓")
    d.see("最初判断保留")
    d.see("待结算", p.locator("article"))
    d.btn("平仓与结算").tap()
    fill(at="2024-11-19T12:30:00")
    for ix in [1, 2]:
        field("pick" + str(ix)).check()
    fill(
        quantity1="10",
        price1="150",
        fee1="0.8",
        quantity2="1",
        price2="2.00",
        fee2="1",
        spot="150",
        note="提前部分平仓",
    )
    commit("平仓与结算")
    d.see("缺少开仓或平仓时的隐含波动率")
    d.see("+147.50")
    d.see("+98.50")
    d.see("1 笔缺少归因数据")
    d.btn("平仓与结算").tap()
    fill(at="2024-11-22T15:59:59")
    field("pick2").check()
    fill(outcome2="expire", quantity2="1", price2="0", fee2="0", spot="145", note="到期作废")
    d.btn("预览变化").tap()
    d.see("到期结算需在到期日美东收盘后记录", dlg)
    fill(at="2024-11-22T16:08:00")
    commit("平仓与结算")
    d.btn("写复盘").tap()
    fill(result="mixed", event_impact="发布前已上行", note="重新核对到期时点")
    commit("写复盘")
    for text in ["发布前已上行", "最初判断保留", "剩余 90", "+49.00", "+398.00", "+447.00", "+299.50"]:
        d.see(text)
    assert "-0.00" not in p.locator("main").inner_text()
    d.intact()
    d.btn("隐藏交易信息").tap()
    d.see("隐私模式已隐藏个人持仓")
    expect(p.get_by_text("最初判断保留")).to_have_count(0)
    d.btn("关闭隐私模式并查看账本").tap()
    date = p.get_by_label("美东开仓或退出日期")
    date.fill("2024-11-20")
    d.see("未找到符合条件的记录")
    date.fill("2024-11-22")
    d.click("发布日核对")
    d.see("重新核对到期时点")
    d.btn("交易列表").tap()
    p.set_viewport_size({"width": 1440, "height": 900})
    p.reload(wait_until="domcontentloaded")
    d.see("+447.00")
    d.see("最初判断保留")
    d.see("归因口径与局限")
    d.click("模拟复盘")
    p.wait_for_url(d.web + "/us/review")
    expect(p.get_by_text("最初判断保留")).to_have_count(0)
    d.intact()

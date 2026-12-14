"""Test-only option quotes through the payoff sandbox, paper ledger, settlement and review."""

import re
from decimal import Decimal

from desk import Desk
from playwright.sync_api import expect


def sandbox(d: Desk):
    page = d.page
    d.register()
    d.go("/us/options?us=NVDA")
    bid = page.locator('button[aria-label^="O:NVDA"][aria-label*="C00145000 Bid"]').first
    occ = bid.get_attribute("aria-label").split(" ")[0].removeprefix("O:")
    bid.click()
    d.btn("载入沙盘").click()
    d.btn("记入模拟账本").click()
    d.btn("确认模拟开仓").click()
    d.btn("平仓").click()
    d.see(occ, d.dialog)
    entry = re.search(r"开仓价\s*\$([\d.]+)", d.dialog.inner_text())
    assert entry
    exit_price = format(Decimal(entry[1]) + 1, ".2f")
    price = d.dialog.get_by_label("平仓或结算价")
    expect(price).to_have_value("")
    price.fill(exit_price)
    d.dialog.get_by_label("平仓复盘备注").fill("核验到期前变化")
    d.see("+$100.00", d.dialog)
    d.btn("确认平仓").click()
    d.dialog.wait_for(state="hidden")
    d.btn("组合复盘").click()
    row = page.get_by_role("row").filter(has_text="核验到期前变化")
    for text in ["NVDA", "145 Call", "已平仓", "$" + exit_price, "+$100.00"]:
        expect(row).to_contain_text(text)
    d.intact()
    page.get_by_role("link", name="个人成交", exact=True).first.click()
    d.see("此组合还没有个人成交")
    with Desk(d.browser, d.web, d.db, d.admin) as other:
        other.register()
        other.go("/us/review")
        other.see("还没有模拟记录")
        expect(other.page.get_by_text("核验到期前变化")).to_have_count(0)

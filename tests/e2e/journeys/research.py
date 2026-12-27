"""Shared note helper using the active `/` QuickStockNotes workflow."""

from __future__ import annotations

from desk import Desk
from market_sample import DAY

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

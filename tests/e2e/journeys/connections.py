"""Two-way sector links and public event cutoff inside a historical close."""

from desk import Desk
from leaders import publication
from market_sample import DAY
from minutes import seed
from playwright.sync_api import expect


def related_evidence(db):
    db.execute(
        """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
           SELECT trade_date,'CONCEPT','BRANCH','算力',symbol FROM screener_daily_snapshot
           WHERE trade_date=? AND symbol>'600600.SH'""", [DAY],
    )
    for key, title, seen in [("local1", "星桥样本的材料进展", "06:40"), ("late1", "未收录的后续消息", "07:01")]:
        db.execute(
            """INSERT INTO intel_raw_items
               (item_id,trade_date,title,source_name,content_hash,symbols_json)
               VALUES(?,?,?,'资料来源','version','["600410.SH"]')""", [key, DAY, title],
        )
        db.execute(
            "INSERT INTO intel_release_times VALUES(?,'version',?,?)",
            [key, f"{DAY} 05:30:00", f"{DAY} {seen}:00"],
        )


def connections(d: Desk):
    try:
        related_evidence(d.db)
        seed(d.db)
        with publication(d.db):
            follow(d)
            compare(d)
    finally:
        d.db.execute("DELETE FROM intraday_vwap_bars WHERE trade_date=? AND import_batch='journey'", [DAY])
        d.db.execute("DELETE FROM sector_member_map WHERE trade_date=? AND sector_code='BRANCH'", [DAY])
        d.db.execute("DELETE FROM intel_release_times WHERE item_id IN ('local1','late1')")
        d.db.execute("DELETE FROM intel_raw_items WHERE item_id IN ('local1','late1')")


def follow(d: Desk):
    p = d.page
    d.register()
    d.go("/theme?panel=detail&day=" + DAY + "&sector=CHECK0")
    d.see("板块成分股")
    d.btn("板块复核").click()
    d.btn("板块与事件", d.dialog).click()
    d.btn("查看大类半导体与电子的关联", d.dialog).wait_for()
    d.click("收盘前 72 小时 · 关联消息 1 条", d.dialog)
    d.see("星桥样本的材料进展", d.dialog)
    expect(d.dialog.get_by_text("未收录的后续消息")).to_have_count(0)
    d.btn("查星桥样本的其他方向", d.dialog).click()
    expect(d.dialog.get_by_role("searchbox")).to_have_value("600410.SH")
    d.btn("查看行业元器件的关联", d.dialog).click()
    d.btn("查看题材算力的关联", d.dialog).wait_for()
    d.dialog.locator("summary").filter(has_text="元器件可能属于算力").click()
    d.btn("成本上升", d.dialog).click()
    d.see("假设元器件成本上升", d.dialog)
    p.set_viewport_size({"width": 320, "height": 640})
    p.evaluate("document.documentElement.dataset.fontLevel='large'")
    assert d.dialog.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    d.btn("查看大类半导体与电子的关联", d.dialog).click()
    d.btn("查看题材星桥材料的关联", d.dialog).wait_for()
    d.dialog.get_by_role("link", name="查看元器件走势与成分股").click()
    d.see("行业共振第")
    d.intact()
    d.btn("板块复核").click()
    d.btn("板块与事件", d.dialog).click()
    d.dialog.get_by_role("link", name="查看半导体与电子走势与成分股").click()
    d.see("大类共振第")
    p.reload()
    d.see("大类共振第")
    d.see("板块成分股")
    d.intact()


def compare(d: Desk):
    p = d.page
    d.go("/theme?panel=detail&day=" + DAY + "&sector=CHECK0")
    d.see("板块成分股")
    rows = p.locator("#theme-stocks")
    for name in ("星桥乙号", "星桥样本"):
        rows.get_by_label("对比" + name, exact=True).check()
    d.btn("走势与事件", rows).click()
    region = rows.get_by_role("region", name="对比走势与事件")
    d.see("星桥样本的材料进展", region)
    d.see("进入趋势前五", region)
    d.btn("当日分时", region).click()
    slider = region.get_by_role("slider", name="选择个股对比时点")
    expect(slider).to_have_attribute("aria-valuetext", "13:00")
    slider.press("ArrowLeft")
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute("aria-valuetext", "09:32")
    d.see("缺记录", region)
    expect(region.get_by_text("进入趋势前五", exact=False)).to_have_count(0)
    d.btn("近5日", region).click()
    d.see("星桥样本的材料进展", region)
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute("aria-valuetext", "2026-12-03")
    expect(region.get_by_text("星桥样本的材料进展")).to_have_count(0)
    assert region.evaluate("e=>e.clientWidth>=e.scrollWidth-1")
    d.intact()

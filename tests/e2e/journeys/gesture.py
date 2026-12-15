"""Q92/100 — real touch gestures on the compact desk and the quote preview."""

from desk import Desk
from playwright.sync_api import expect


def swipe_and_preview(d: Desk):
    d.register()
    page = d.page
    cdp = d.context.new_cdp_session(page)
    chart = page.locator('section[aria-label="行情图"]')
    symbol_attr = "data-research-symbols"

    def finger(kind, x=0, y=0):
        cdp.send("Input.dispatchTouchEvent", {
            "type": "touch" + kind,
            "touchPoints": [] if kind == "End" else [{"x": x, "y": y}],
        })

    def slide(el, distance, y_fraction=0.5):
        rect = el.bounding_box()
        assert rect
        x = rect["x"] + rect["width"] * 0.55
        y = rect["y"] + rect["height"] * y_fraction
        finger("Start", x, y)
        for index in range(1, 6):
            finger("Move", x + distance * index / 5, y)
        finger("End")
        page.wait_for_timeout(280)  # Allow momentum and trailing compatibility clicks.

    def check_fit(width, height):
        page.set_viewport_size({"width": width, "height": height})
        footer = d.dialog.locator("footer[data-stock-actions]")
        expect(footer).to_be_in_viewport()
        assert footer.evaluate("""bar => bar.clientWidth >= bar.scrollWidth &&
            bar.children.length === 6 && Array.from(bar.children).every(button =>
              button.clientHeight >= 44 && button.scrollWidth <= button.clientWidth)""")
        assert d.dialog.evaluate("""dialog => Array.from(dialog.querySelectorAll('header, header div, section, div'))
            .every(el => !el.clientWidth || el.scrollWidth <= el.clientWidth + 1)""")
        d.intact()

    d.btn("历史区间", chart).wait_for()
    header = chart.locator("header").first
    expect(chart).to_have_attribute(symbol_attr, "600410.SH")
    slide(header, -110)
    expect(chart).to_have_attribute(symbol_attr, "300502.SZ")
    slide(header, 110)
    expect(chart).to_have_attribute(symbol_attr, "600410.SH")
    slide(header, -15)
    expect(chart).to_have_attribute(symbol_attr, "600410.SH")
    slide(chart.locator(".pgc-main-plot"), -100)
    expect(chart).to_have_attribute(symbol_attr, "600410.SH")

    d.btn("股票列表").tap()
    row = page.locator('[data-stock-symbol="600410.SH"]').first
    expect(row).to_be_in_viewport()
    bounds = row.bounding_box()
    assert bounds
    finger("Start", bounds["x"] + 100, bounds["y"] + 24)
    page.wait_for_timeout(610)
    finger("End")
    d.btn("关闭快览").wait_for()
    d.see("1 /", d.dialog)
    d.see("星桥样本", d.dialog)
    page.wait_for_timeout(220)
    check_fit(320, 568)
    slide(d.dialog.locator("header").first, -96, 0.16)
    d.see("2 /", d.dialog)
    d.see("300502", d.dialog)
    for width, height in [(320, 568), (360, 740), (390, 844), (430, 850)]:
        check_fit(width, height)
    d.btn("关闭快览").tap()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(row).to_be_in_viewport()
    expect(chart).to_have_attribute(symbol_attr, "600410.SH")
    cdp.detach()

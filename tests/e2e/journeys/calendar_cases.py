"""Keyboard navigation, exact date previews and return focus across market workspaces."""

from desk import Desk
from playwright.sync_api import expect


def calendar(d: Desk):
    d.register()
    p = d.page

    def inside():
        rect = d.dialog.bounding_box()
        size = p.viewport_size
        assert rect["x"] >= 0 and rect["x"] + rect["width"] <= size["width"] + 1, rect
        assert rect["y"] >= 0 and rect["y"] + rect["height"] <= size["height"] + 1, rect
        assert d.dialog.evaluate("(d)=>d.scrollWidth<=d.clientWidth+1")
        d.intact()

    def arrow(key, day):
        p.keyboard.press(key)
        expect(d.dialog.locator('[data-iso="' + day + '"]')).to_be_focused()

    d.go("/review")
    trigger = p.get_by_title("打开交易日历", exact=True).first
    trigger.click()
    arrow("ArrowUp", "2026-11-27")
    arrow("ArrowDown", "2026-12-04")
    arrow("Home", "2026-11-30")
    arrow("End", "2026-12-04")
    for w, h in [(1440, 900), (320, 568), (920, 420), (1440, 900)]:
        p.set_viewport_size({"width": w, "height": h})
        p.wait_for_function("""() => {
            const el = document.querySelector('[role="dialog"]');
            if (!el) return false;
            const box = el.getBoundingClientRect();
            return box.width === Math.min(362,innerWidth - 16) && box.right <= innerWidth && box.bottom <= innerHeight;
        }""")
        inside()
    p.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(trigger).to_contain_text("2026-12-04")
    trigger.click()
    arrow("Home", "2026-11-30")
    p.keyboard.press("Enter")
    expect(trigger).to_contain_text("2026-11-30")
    expect(trigger).to_be_focused()
    d.go("/screener?mode=auction&day=2026-12-04")
    auc = p.get_by_title("打开竞价日历").first
    expect(auc).to_contain_text("2026-12-04")
    auc.click()
    expect(d.dialog.locator('[data-iso="2026-12-04"]')).to_be_focused()
    arrow("ArrowRight", "2026-12-07")
    d.see("仍可核对盘前计划")
    expect(d.dialog.get_by_text("领涨主线", exact=False)).to_have_count(0)
    inside()
    p.keyboard.press("Escape")
    expect(auc).to_be_focused()
    expect(auc).to_contain_text("2026-12-04")
    auc.click()
    arrow("ArrowRight", "2026-12-07")
    p.keyboard.press("Enter")
    expect(auc).to_contain_text("2026-12-07")
    d.intact()

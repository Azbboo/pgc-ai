"""Q86–100. Retain the selected row on resize and keep chart controls reachable by touch."""

from desk import Desk
from playwright.sync_api import expect
from selects import choose_option


def settled(page):
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())) )")


def sizing(d: Desk):
    d.register()
    page = d.page
    pane = page.get_by_label("个股列表", exact=True)
    rows = pane.locator("[data-stock-symbol]")
    late = rows.nth(8)
    symbol = late.get_attribute("data-stock-symbol")
    late.click()
    row = pane.locator('[data-stock-symbol][aria-current="true"]')
    expect(row).to_have_attribute("data-stock-symbol", symbol)

    def visible():
        settled(page)
        bounds = row.evaluate("""r => {
            const v = r.closest('.desk-scroll').getBoundingClientRect(), b = r.getBoundingClientRect();
            return [b.top - v.top, v.bottom - b.bottom];
        }""")
        assert min(bounds) >= -1, bounds

    for width, height in [(1440, 900), (1280, 720), (1024, 620), (1240, 600)]:
        page.set_viewport_size({"width": width, "height": height})
        visible()
    d.btn("更多工具箱").click()
    d.btn("看盘偏好设置").click()
    sizes = []
    for label in ("舒适", "紧凑", "大", "舒适"):
        d.btn(label, d.dialog).click()
        visible()
        sizes.append(row.evaluate("r => [r.clientHeight, parseFloat(getComputedStyle(r).fontSize)]"))
    assert sizes[0][0] > sizes[1][0] and sizes[3][0] > sizes[2][0], sizes
    assert sizes[1][1] < sizes[2][1] and sizes[2][1] == sizes[3][1], sizes
    d.btn("关闭设置弹窗").click()
    row.evaluate("r => r.closest('.desk-scroll').scrollTop = 0")
    settled(page)
    page.set_viewport_size({"width": 1150, "height": 590})
    settled(page)
    assert row.evaluate("""r => {
        const v = r.closest('.desk-scroll');
        return v.scrollTop === 0 && r.getBoundingClientRect().top > v.getBoundingClientRect().bottom;
    }""")
    d.btn("按现价降序排列", pane).click()
    visible()
    d.intact()


def tools(d: Desk):
    d.register()
    page = d.page
    chart = page.locator('section[aria-label="行情图"]')
    d.btn("历史区间", chart).wait_for()
    scenes = page.locator(".pgc-watch-scenes")
    for width, height in [(320, 568), (360, 740), (390, 844), (540, 850), (767, 900)]:
        page.set_viewport_size({"width": width, "height": height})
        settled(page)
        for box in (scenes, chart):
            assert box.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), width
        assert scenes.evaluate("""el => {
            const visible = Array.from(el.querySelectorAll('button,a')).filter(b => b.clientWidth > 0);
            return visible.length === 6 && visible.every(b => b.clientWidth >= 40 && b.clientHeight >= 40);
        }""")
        trigger = "更多图表工具" if chart.evaluate("el => el.clientWidth < 480") else "工具"
        expect(d.btn(trigger, chart)).to_be_in_viewport(ratio=0.99)
        if width == 320:
            d.btn("展开行情明细").tap()
            d.see("振幅", chart)
            d.btn("收起行情明细").tap()
        d.intact()
    page.set_viewport_size({"width": 390, "height": 844})
    more = d.btn("更多图表工具")
    for layout in ("双图对比", "四宫格", "单图"):
        more.tap()
        d.btn(layout, d.dialog).tap()
        expect(more).to_be_focused()
        more.tap()
        expect(d.btn(layout, d.dialog)).to_have_attribute("aria-pressed", "true")
        page.keyboard.press("Escape")
        expect(more).to_be_focused()
        d.intact()
    d.btn("指标").tap()
    visible = d.btn("均线", chart)
    original = visible.get_attribute("aria-pressed")
    visible.tap()
    expect(visible).not_to_have_attribute("aria-pressed", original)
    page.keyboard.press("Escape")
    expect(d.btn("指标")).to_be_focused()
    watch = d.btn("更多看盘工具")
    watch.tap()
    d.btn("布局", d.dialog).tap()
    d.see("看盘模板")
    d.click("趋势研究")
    expect(watch).to_be_focused()
    expect(d.btn("周K")).to_have_attribute("aria-pressed", "true")
    bottom_more = page.locator("[data-mobile-menu]")
    bottom_more.tap()
    d.btn("偏好设置").tap()
    d.btn("关闭设置弹窗").tap()
    expect(bottom_more).to_be_focused()
    d.intact()


def linked(d: Desk):
    d.register()
    first = d.page
    second = d.context.new_page()
    second.on("pageerror", lambda err: d.errors.append(type(err).__name__))
    second.on("websocket", d.socket_opened)
    second.goto(d.web + "/", wait_until="domcontentloaded")

    def click(page, button):
        page.get_by_role("button", name=button, exact=True).first.click()

    def sync(page):
        click(page, "布局")
        click(page, "联动与同步")
        click(page, "金组")
        page.get_by_role("button", name="跨设备布局与历史").click()
        return page.get_by_label("已同步的布局", exact=True)

    listing = sync(first)
    click(first, "专业模式")
    first.get_by_label("布局名称").fill("双屏研究")
    click(first, "同步本机布局")
    expect(listing).to_have_text("双屏研究 · 第 1 版")
    mirror = sync(second)
    choose_option(mirror, label="双屏研究 · 第 1 版")
    click(first, "标准模式")
    click(first, "更新此版")
    expect(listing).to_have_text("双屏研究 · 第 2 版")
    click(second, "更新此版")
    expect(second.get_by_role("alert").filter(has_text="另一台设备已更新")).to_be_visible()
    click(second, "刷新布局版本")
    expect(mirror).to_have_text("双屏研究 · 第 2 版")
    click(second, "应用")
    click(second, "撤销本机应用")
    click(second, "恢复为新版")
    expect(mirror).to_have_text("双屏研究 · 第 3 版")
    for page in (first, second):
        click(page, "关闭布局")
        expect(page.get_by_label("切换窗口联动组")).to_have_attribute("data-select-value", "amber")

    def choose(symbol):
        first.locator(f'aside [data-stock-symbol="{symbol}"]').first.click()
        expect(first.locator('section[aria-label="行情图"]')).to_have_attribute("data-research-symbols", symbol)

    chart = second.locator('section[aria-label="行情图"]')
    group = second.get_by_label("切换窗口联动组")
    choose("600519.SH")
    expect(chart).to_have_attribute("data-research-symbols", "600519.SH")
    choose_option(group, "violet")
    group.blur()
    choose("600410.SH")
    settled(second)
    expect(chart).to_have_attribute("data-research-symbols", "600519.SH")
    choose_option(group, "amber")
    click(second, "布局")
    choose("300502.SZ")
    click(second, "关闭布局")
    expect(chart).to_have_attribute("data-research-symbols", "600519.SH")
    click(second, "跟随 300502")
    expect(chart).to_have_attribute("data-research-symbols", "300502.SZ")
    d.intact()
    second.close()


def keyboard(d: Desk):
    d.register()
    p = d.page
    for name in ["看盘偏好设置", "快捷键指南 (?)"]:
        tools = d.btn("更多工具箱")
        tools.click()
        d.btn(name).click()
        expect(d.dialog).to_be_visible()
        p.keyboard.press("Escape")
        expect(tools).to_be_focused()
    for name in ["消息中心", "搜索股票或功能", "时光机练盘", "布局", "速记成交"]:
        trigger = d.btn(name)
        trigger.click()
        expect(d.dialog).to_be_visible()
        p.keyboard.press("Escape")
        expect(trigger).to_be_focused()
    p.keyboard.press("b")
    expect(d.dialog.get_by_role("heading", name="速记成交")).to_be_visible()
    d.btn("模拟组合", d.dialog).click()
    expect(d.btn("模拟组合", d.dialog)).to_have_attribute("aria-pressed", "true")
    p.keyboard.press("Escape")
    expect(d.dialog).not_to_be_visible()
    d.btn("账户与设置").click()
    d.click("看盘偏好设置")
    d.btn("关闭设置弹窗").click()
    expect(d.btn("账户与设置")).to_be_focused()

    chart = p.locator('section[aria-label="行情图"]')
    initial = chart.get_attribute("data-research-symbols")
    d.btn("搜索股票或功能").click()
    query = p.get_by_role("combobox", name="搜索股票或功能")
    query.fill("600411")
    p.get_by_role("option").filter(has_text="星桥乙号").first.wait_for()
    for key, code, composing in [("Enter", 13, True), ("Enter", 229, False), ("Escape", 229, False)]:
        query.evaluate("""(el, args) => el.dispatchEvent(new KeyboardEvent("keydown", {
            bubbles: true, cancelable: true, key: args[0], keyCode: args[1], isComposing: args[2]
        }))""", [key, code, composing])
        settled(p)
        expect(query).to_be_focused()
        expect(chart).to_have_attribute("data-research-symbols", initial)
    query.press("Enter")
    expect(chart).to_have_attribute("data-research-symbols", "600411.SH")

    row = p.locator('aside [data-stock-symbol="600410.SH"]').first
    row.press("Shift+F10")
    expect(p.get_by_role("menuitem", name="原位快览")).to_be_focused()
    p.keyboard.press("End")
    expect(p.get_by_role("menuitem", name="打开个股副驾驶")).to_be_focused()
    p.keyboard.press("Home")
    p.keyboard.press("Enter")
    d.btn("关闭快览").wait_for()
    p.keyboard.press("ArrowRight")
    d.see("2 /", d.dialog)
    p.keyboard.press("Escape")
    expect(row).to_be_focused()
    expect(chart).to_have_attribute("data-research-symbols", "600411.SH")
    row.click(button="right")
    p.get_by_role("menuitem", name="原位快览").wait_for()
    p.keyboard.press("Escape")
    expect(row).to_be_focused()
    d.intact()


def tabs(d: Desk):
    p = d.page
    d.register()
    chart = p.locator('section[aria-label="行情图"]')
    d.btn("周K").click()
    d.btn("更多工具箱").click()
    d.btn("新建工作标签").click()
    query = p.get_by_role("combobox", name="搜索股票或功能")
    query.fill("600411")
    p.get_by_role("option").filter(has_text="星桥乙号").first.wait_for()
    query.press("Enter")
    d.btn("日K").click()

    def showing(symbol, period):
        expect(chart).to_have_attribute("data-research-symbols", symbol)
        expect(d.btn(period)).to_have_attribute("aria-pressed", "true")

    strip = p.get_by_role("group", name="工作标签", exact=True)
    showing("600411.SH", "日K")
    root = p.locator("html")
    expect(root).to_have_attribute("data-nav-mode", "flight")
    d.btn("更多工具箱").click()
    d.btn("切换为经典侧栏").click()
    expect(root).to_have_attribute("data-nav-mode", "classic")
    rail = p.get_by_role("complementary", name="主视图导航栏")
    expect(rail.get_by_role("link")).to_have_count(6)
    showing("600411.SH", "日K")
    d.btn("600410 · 周线", strip).click()
    showing("600410.SH", "周K")
    d.btn("看盘偏好设置", rail).click()
    for label, value in [("时间轨", "flight"), ("经典侧栏", "classic")]:
        d.btn(label, d.dialog).click()
        expect(d.btn(label, d.dialog)).to_have_attribute("aria-pressed", "true")
        expect(root).to_have_attribute("data-nav-mode", value)
    d.btn("关闭设置弹窗").click()
    d.btn("600411 · 日线", strip).click()
    showing("600411.SH", "日K")
    strip.get_by_title("关闭标签").last.click()
    showing("600410.SH", "周K")
    d.btn("切换为时间轨导航", rail).click()
    expect(root).to_have_attribute("data-nav-mode", "flight")
    expect(rail).to_have_count(0)
    d.btn("更多工具箱").click()
    d.btn("恢复上个标签").click()
    showing("600411.SH", "日K")
    d.btn("布局").click()
    d.btn("行情与首页").click()
    d.btn("涨跌幅在前").click()
    p.get_by_label("近20日走势", exact=True).uncheck()
    d.btn("关闭布局").click()
    fields = p.locator('aside [data-stock-symbol="600410.SH"] > span:first-child > span.font-mono-num')
    expect(fields.first).to_have_text("+10.09%")
    expect(fields.last).to_have_text("14.07")

    d.btn("更多工具箱").click()
    d.btn("看盘偏好设置").click()
    for label, value, tone in [
        ("纯黑战情", "oled", "dark"), ("冰川悬浮", "daylight", "light"),
        ("暗金殿堂", "amber", "dark"), ("影青玉瓷", "celadon", "light"),
        ("工业控台", "console", "dark"),
        ("暖宣报刊", "paper", "light"), ("午夜暗房", "midnight", "dark"),
    ]:
        d.btn(label, d.dialog).click()
        expect(root).to_have_attribute("data-optic", value)
        expect(root).to_have_attribute("data-tone", tone)
    for label, color in [("绿涨红跌", "rgb(8, 153, 129)"), ("红涨绿跌", "rgb(242, 54, 69)")]:
        d.btn(label).click()
        expect(fields.first).to_have_css("color", color)
    amber = d.btn("暗金殿堂", d.dialog)
    amber.evaluate("button => button.scrollIntoView({block: 'start'})")
    assert amber.evaluate("""button => {
        const { x, y, width, height } = button.getBoundingClientRect();
        return button.contains(document.elementFromPoint(x + width / 2, y + height / 2));
    }"""), "滚回主题区时，设置标题不应挡住色卡"
    amber.click()
    p.emulate_media(color_scheme="light")
    follow = p.get_by_label("跟随系统明暗", exact=True)
    follow.check()
    expect(root).to_have_attribute("data-optic", "paper")
    p.emulate_media(color_scheme="dark")
    expect(root).to_have_attribute("data-optic", "amber")
    d.btn("冰川悬浮", d.dialog).click()
    expect(follow).not_to_be_checked()
    d.btn("关闭设置弹窗").click()
    switcher = d.btn("切换看盘主题")
    switcher.click()
    expect(switcher).to_have_attribute("aria-expanded", "true")
    d.btn("切至深色").click()
    expect(root).to_have_attribute("data-optic", "amber")
    d.btn("影青玉瓷").click()
    expect(root).to_have_attribute("data-tone", "light")
    p.keyboard.press("Escape")
    expect(switcher).to_have_attribute("aria-expanded", "false")
    expect(switcher).to_be_focused()
    showing("600411.SH", "日K")
    d.intact()

"""Q105/112–117/121. Mobile chain, explicit assumptions, evidence and replayable stress tests."""

import json
import math
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from desk import Desk
from playwright.sync_api import expect
from selects import choose_option


def assumptions(d: Desk):
    d.register()
    page = d.page
    sent = []

    def observe(request):
        if "/us/lab/simulate" in request.url and request.method == "POST":
            sent.append(request.post_data_json)

    page.on("request", observe)
    page.set_viewport_size({"width": 320, "height": 568})
    d.go("/us/lab?us=AMD")  # Enabled with no prices in this isolated store.
    spot = page.get_by_label("假设标的基准价")
    price = page.get_by_label("入场价 ($)", exact=True).first
    iv = page.get_by_label("IV (%)", exact=True).first
    expiry = page.get_by_label("到期日", exact=True).first
    strike = page.get_by_label("行权价", exact=True).first
    for field in [spot, strike, expiry, price, iv]:
        expect(field).to_have_value("")
    for name in ["记入模拟账本", "加入比较", "保存模板", "压力测试"]:
        expect(d.btn(name)).to_be_disabled()

    spot.fill("139.90")
    first = datetime.now(ZoneInfo("America/New_York")).date()
    expiry.fill((first + timedelta(days=35 + (4 - first.weekday()) % 7)).isoformat())
    expect(strike).to_have_value("140")
    price.press_sequentially("0.25")
    expect(price).to_have_value("0.25")
    page.wait_for_timeout(240)  # Pass the simulation debounce window.
    assert not sent
    expect(d.btn("记入模拟账本")).to_be_disabled()
    with page.expect_response(lambda r: "/us/lab/simulate" in r.url and r.request.method == "POST") as response:
        iv.fill("36.7")
    assert response.value.ok
    assert sent[-1]["spot_price"] == 139.90
    assert sent[-1]["legs"][0]["entry_price"] == 0.25
    assert math.isclose(sent[-1]["legs"][0]["iv"], 0.367, abs_tol=1e-12)
    d.btn("记入模拟账本").tap()
    d.see("假设参数", d.dialog)
    d.see("$25.00", d.dialog)
    d.btn("继续编辑").tap()
    iv.clear()
    expect(d.btn("记入模拟账本")).to_be_disabled()
    d.see("等待核对组合合约")
    d.intact()

    d.go("/us/options?us=NVDA")
    bid = page.locator('button[aria-label^="O:NVDA"][aria-label*="C00145000 Bid"]').first
    bid.wait_for()
    d.btn("合约", page.get_by_role("group", name="期权布局")).tap()
    bid.tap()
    load = d.btn("载入沙盘")
    expect(load).to_be_in_viewport()
    load.tap()
    expect(price).not_to_have_value("")
    d.see("历史快照 · 美东", page.locator("fieldset").first)
    d.btn("记入模拟账本").tap()
    d.see("历史快照 · 美东", d.dialog)
    d.btn("继续编辑").tap()
    strike.fill("152")
    for field in [price, iv]:
        expect(field).to_have_value("")
    expect(d.btn("记入模拟账本")).to_be_disabled()
    d.intact()


def scenarios(d: Desk):
    d.register()
    page = d.page
    d.go("/us/options?us=NVDA")
    bid = page.locator('button[aria-label^="O:NVDA"][aria-label*="C00145000 Bid"]').first
    bid.wait_for()
    occ = bid.get_attribute("aria-label").split(" ")[0]
    for name in ("配置合约列", "敏感度", "前移 Gamma", "应用 6 列"):
        d.btn(name).tap()
    headers = page.locator("thead th").all_text_contents()
    assert [h.replace(" ", "") for h in headers] == [
        "Vega", "Theta", "Delta", "Gamma", "IV", "CallMid", "行权价",
        "PutMid", "IV", "Gamma", "Delta", "Theta", "Vega",
    ], headers
    d.btn("结构研究").tap()
    d.see("持仓覆盖")
    d.see("估算口径与局限")
    d.btn("敞口绝对值").tap()
    d.btn("查看合约 " + occ).tap()
    d.see(occ)
    d.btn("载入沙盘").tap()

    price = page.get_by_label("入场价 ($)", exact=True)
    expect(price.first).not_to_have_value("")
    d.btn("加入比较").tap()
    choose_option(page.get_by_label("策略组合预设"), "VERTICAL_SPREAD")
    expect(price).to_have_count(2)
    price.last.fill("0.80")
    d.btn("加入比较").tap()
    page.get_by_role("button", name=re.compile("压力测试.*2")).first.tap()
    d.btn("宏观").tap()
    fee = d.dialog.get_by_label("手续费 / 张")
    fee.clear()
    expect(d.btn("保存复算文件")).to_be_disabled()
    fee.fill("0.65")
    save = d.btn("保存复算文件")
    expect(save).to_be_enabled()
    with page.expect_download() as file:
        save.tap()
    export = file.value
    assert export.suggested_filename.endswith(".pgcstress")
    data = export.path().read_text()
    assert data.startswith("PGC Stress v1\n")
    inputs = json.loads(data.split("\n", 1)[1])
    legs = inputs["candidates"]
    assert len(legs) == 2 and len(legs[1]["legs"]) == 2
    assert legs[0]["legs"][0]["occ_symbol"] == occ
    assert legs[0]["legs"][0]["basis"] == "chain"
    assert legs[1]["legs"][1]["basis"] == "assumed"
    assert inputs["fee_per_contract"] == 0.65
    assert inputs["shocks"][0]["name"] == "波动放大"
    d.btn("关闭压力测试").tap()
    page.get_by_label("选择复算文件").set_input_files({
        "name": export.suggested_filename,
        "mimeType": "application/octet-stream",
        "buffer": data.encode(),
    })
    d.see("文件复算 · 输入假设", d.dialog)
    expect(d.btn("保存复算文件")).to_be_enabled()
    d.btn("关闭压力测试").tap()

    expect(price.last).to_have_value(re.compile(r"^0\.80?$"))
    d.btn("记入模拟账本").tap()
    d.see("历史快照", d.dialog)
    d.see("假设参数", d.dialog)
    d.btn("确认模拟开仓").tap()
    expect(page.get_by_role("dialog")).to_have_count(0)
    d.btn("组合复盘").tap()
    d.see("同组 2 腿")
    d.see("145 Call")
    d.see("155 Call")
    d.see("历史快照 · 美东")
    d.see("假设参数")
    d.intact()


def retry_submission(d: Desk):
    """Let the first write succeed and lose just its response."""
    page = d.page
    d.register()
    d.go("/us/options?us=NVDA")
    page.locator('button[aria-label^="O:NVDA"][aria-label*="C00145000 Bid"]').first.click()
    d.btn("载入沙盘").click()
    d.btn("记入模拟账本").click()
    d.dialog.get_by_label("开仓依据").fill("只检验原记录")
    submissions = []

    def drop_first(route):
        if route.request.method != "POST":
            return route.fallback()
        submissions.append(route.request.post_data_json["request_id"])
        if len(submissions) == 1:
            response = route.fetch()
            assert response.ok
            return route.abort("connectionreset")
        return route.fallback()

    page.route("**/api/v1/us/positions", drop_first)
    d.btn("确认模拟开仓").click()
    d.see("尚未收到开仓确认", d.dialog)
    d.btn("确认模拟开仓").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert len(submissions) == 2 and len(set(submissions)) == 1
    page.unroute("**/api/v1/us/positions", drop_first)
    page.reload()
    expect(page.get_by_role("button", name="平仓", exact=True)).to_have_count(1)
    d.btn("平仓").click()
    d.see("只检验原记录", d.dialog)
    d.dialog.get_by_label("平仓或结算价").fill("0")
    note = d.dialog.get_by_label("平仓复盘备注")
    expect(note).to_have_value("")
    note.fill("保留原假设再核对")
    d.btn("确认平仓").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    d.btn("组合复盘").click()
    row = page.get_by_role("row").filter(has_text="保留原假设再核对")
    expect(row).to_have_count(1)
    for text in ["只检验原记录", "历史快照 · 美东", "已平仓"]:
        expect(row).to_contain_text(text)
    d.intact()


def draft(d: Desk):
    d.register()
    p = d.page
    p.set_viewport_size({"width": 320, "height": 568})
    d.go("/us/options?us=NVDA")
    d.btn("期权工具").tap()
    d.btn("副驾驶", p.get_by_role("group", name="期权工具")).tap()
    question = p.get_by_label("期权分析问题")
    budget = p.get_by_label("最大亏损预算（美元）")
    expect(budget).to_have_value("")
    question.fill("温和看涨，最大亏损不超过 1 美元")
    d.btn("生成策略草案").tap()
    expect(p.get_by_role("alert").filter(has_text="预算").first).to_be_visible()
    expect(d.btn("载入盈亏沙盘")).to_have_count(0)

    budget.fill("1000")
    with p.expect_response("**/us/copilot/strategy-draft") as pending:
        d.btn("构建限定亏损的看涨策略").tap()
    result = pending.value.json()
    assert result["underlying"] == "NVDA" and result["snapshot_id"]
    assert 0 < result["max_loss_usd"] <= 1000
    view = p.get_by_label("期权策略草案")
    d.see("历史快照 · 美东", view)
    expect(view.locator("li")).to_have_count(len(result["legs"]))
    assert view.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    d.btn("继续提问或修改预算").tap()
    expect(question).to_be_focused()
    budget.fill("1500")
    expect(d.btn("载入盈亏沙盘")).to_have_count(0)
    d.btn("生成策略草案").tap()
    d.btn("载入盈亏沙盘").tap()

    fields = p.locator("fieldset")
    expect(fields).to_have_count(len(result["legs"]))
    for index, leg in enumerate(result["legs"]):
        row = fields.nth(index)
        d.see("历史快照 · 美东", row)
        expect(row.get_by_label("到期日", exact=True)).to_have_value(leg["expiration"])
        for name, key in [("买卖方向", "side"), ("期权类型", "option_type")]:
            expect(row.get_by_label(name, exact=True)).to_have_attribute("data-select-value", leg[key])
        for name, key in [("入场价 ($)", "entry_price"), ("行权价", "strike"), ("张数", "contracts")]:
            assert float(row.get_by_label(name, exact=True).input_value()) == leg[key]
        assert math.isclose(float(row.get_by_label("IV (%)", exact=True).input_value()), 100 * leg["iv"])
    d.intact()

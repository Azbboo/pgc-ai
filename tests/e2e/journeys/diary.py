import secrets
import time

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect


def diary(d: Desk):
    password = secrets.token_urlsafe(20)
    with Desk(d.browser, d.web, d.db, d.admin, mobile=True) as phone:
        d.register(password=password)
        start = time.monotonic()
        d.go("/trade?tab=review")
        page = d.page
        date = page.get_by_label("复盘日期", exact=True)
        date.fill(DAY)
        d.see("42 家涨停")
        form = page.get_by_role("region", name="三分钟复盘")
        d.btn("已记全", form).click()
        d.btn("没有", form).click()
        thought = "不追涨，回看成交额依据"
        memo = "次日先观察成交变化"
        reflection = form.get_by_placeholder("可选，写一句心得")
        reflection.fill(thought)
        form.get_by_placeholder("可选，保留在当日复盘").fill(memo)
        d.btn("前一天", form).click()
        expect(reflection).to_have_value("")
        d.btn("后一天", form).click()
        expect(reflection).to_have_value(thought)
        d.btn("模拟组合").click()
        expect(reflection).to_have_value("")
        d.btn("真实记录").click()
        expect(date).to_have_value(DAY)
        expect(reflection).to_have_value(thought)
        d.btn("保存当日复盘").click()
        d.see(memo, form)
        assert time.monotonic() - start < 180
        page.reload()
        date.fill(DAY)
        d.see(memo, form)
        d.btn("修改复盘").click()
        reflection.fill("桌面还有补记")
        phone.login(d.username, password)
        phone.go("/trade?tab=review&day=" + DAY)
        phone.see(memo)
        phone.btn("修改复盘").click()
        body = phone.page.get_by_placeholder("可选，写一句心得")
        body.fill("手机单独复核")
        phone.btn("保存当日复盘").click()
        phone.see("手机单独复核")
        phone.intact()
        if d.btn("保存当日复盘").is_enabled():
            d.btn("保存当日复盘").click()
        d.see("另一个窗口已更新当日复盘")
        expect(reflection).to_have_value("桌面还有补记")
        d.see("手机单独复核")
        d.btn("保留草稿，重新核对").click()
        d.btn("保存当日复盘").click()
        d.see("桌面还有补记", form)
        d.see("修改记录 · 3 版")
        d.click("修改记录 · 3 版")
        d.see("手机单独复核")
        d.see(thought)
        d.intact()
        assert not d.db.fetch_scalar(
            "SELECT count(*) FROM user_trade_journal WHERE user_id=? AND account='paper'", [d.owner]
        )
        d.go("/")
        d.btn("今日总览").click()
        d.see(memo)
        page.get_by_text(memo, exact=False).first.click()
        expect(date).to_have_value(DAY)
        d.see("桌面还有补记", form)


def revision(d: Desk):
    from app.domains.review.personal_trades import ChangeRequest, load_journal

    password = secrets.token_urlsafe(20)
    d.register(password=password)

    def fill(side, revision):
        data = ChangeRequest(
            account="actual",
            book_id="main",
            revision=revision,
            event={
                "kind": "fill",
                "symbol": "600410.SH",
                "name": "星桥样本",
                "at": DAY + ("T11:01" if side == "buy" else "T14:50"),
                "side": side,
                "price": 13,
                "quantity": 100,
                "fee": 0,
            },
        )
        return load_journal(d.db, d.owner, "actual", data)

    fill("buy", 0)
    d.go("/trade?tab=fills")

    def total(label):
        return d.page.get_by_text(label, exact=True).locator("..").locator("dd")

    expect(total("累计已实现")).to_have_text("—")
    d.btn("复盘与更正").click()
    note = d.page.get_by_placeholder("哪些判断得到验证？有什么值得再次检查？")
    note.fill("桌面先记录，再看证据")
    with Desk(d.browser, d.web, d.db, d.admin, mobile=True) as phone:
        phone.login(d.username, password)
        phone.go("/trade?tab=fills")
        phone.btn("复盘与更正").click()
        phone.page.get_by_placeholder("哪些判断得到验证？有什么值得再次检查？").fill("手机补充了当时依据")
        phone.btn("保存复盘").click()
        phone.see("手机补充了当时依据")
        phone.intact()
        if d.btn("保存复盘").is_enabled():
            d.btn("保存复盘").click()
        d.see("另一窗口已更新这笔复盘")
        expect(note).to_have_value("桌面先记录，再看证据")
        expect(d.btn("保存复盘")).to_be_disabled()
        d.btn("使用最新复盘").click()
        expect(note).to_have_value("手机补充了当时依据")
    d.btn("撤销成交").click()
    fill("sell", 2)
    d.btn("刷新账本").click()
    d.see("账本已有更新，请取消后重新核对成交")
    expect(d.btn("确认撤销")).to_be_disabled()
    expect(total("累计已实现")).to_have_text("0.00")
    expect(total("浮动盈亏")).to_have_text("—")
    assert len(load_journal(d.db, d.owner, "actual")["fills"]) == 2
    d.intact()


def cite(d: Desk):
    from app.domains.review.personal_trades import ChangeRequest, load_journal

    password = secrets.token_urlsafe(20)
    d.register(password=password)
    first = dict(
        kind="fill",
        symbol="600410.SH",
        name="星桥样本",
        at=DAY + "T10:00",
        side="buy",
        price=12,
        quantity=100,
    )
    for rev, event in enumerate(
        (
            first,
            dict(first, at=DAY + "T11:02"),
            dict(
                kind="review",
                seq=1,
                discipline="unplanned",
                note="最早记录",
                lesson="看清时点",
                mistake="timing",
            ),
        )
    ):
        load_journal(
            d.db,
            d.owner,
            "actual",
            ChangeRequest(revision=rev, account="actual", book_id="main", event=event),
        )
    d.go("/trade?tab=fills&fill=2")
    d.btn("引用旧案例").click()
    d.page.get_by_label("查找旧案例").fill("时点")
    d.click("看清时点")
    d.see("待引用")
    note = d.page.get_by_role("textbox", name="个人复盘")
    note.fill("自己的判断")
    with Desk(d.browser, d.web, d.db, d.admin, mobile=True) as phone:
        phone.login(d.username, password)
        phone.go("/trade?tab=fills&fill=1")
        memo = phone.page.get_by_placeholder("写下一条改进办法或可复用经验")

        def correct(message):
            memo.fill(message)
            phone.btn("保存复盘").click()
            phone.see(message)
            phone.intact()

        correct("检查时段")
        d.btn("刷新账本").click()
        d.see("原案例已有变化")
        expect(d.btn("保存复盘")).to_be_disabled()
        expect(note).to_have_value("自己的判断")
        d.btn("改选案例").click()
        d.page.get_by_label("查找旧案例").fill("时机")
        d.click("检查时段")
        d.btn("保存复盘").click()
        d.see("复盘时引用")
        phone.go("/trade?tab=fills&fill=1")
        correct("核对成交量")
        d.page.reload()
        d.see("原案例已修改")
        d.see("检查时段")
        d.intact()
        phone.go("/trade?tab=fills&fill=2")
        phone.see("原案例已修改")
        phone.btn("移除引用").click()
        with phone.page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/user/trades")
        ) as committed:
            phone.btn("保存复盘").click()
        assert committed.value.ok
        phone.page.reload()
        phone.see("自己的判断")
        expect(phone.btn("移除引用")).to_have_count(0)
        phone.intact()
    last = load_journal(d.db, d.owner, "actual", book_id="main")["fills"][-1]
    assert last["case_ref"] is None
    assert last["review_history"][0]["case_snapshot"]["lesson"] == "检查时段"

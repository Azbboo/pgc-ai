"""Round-level attribution, private re-evaluation and the boundary with paper trading."""

import re
from datetime import date, timedelta

from desk import Desk
from playwright.sync_api import expect
from selects import choose_option


def seed_rounds(d: Desk):
    from app.domains.review.personal_trades import ChangeRequest, load_journal

    owner = d.owner
    revision = 0

    def save(**event):
        nonlocal revision
        request = ChangeRequest(account="actual", book_id="main", revision=revision, event=event)
        revision = load_journal(d.db, owner, "actual", request)["revision"]
        return revision

    for i in range(12):
        start = date(2026, 9, 2) + timedelta(days=i * 7)
        symbol, name = [("600410.SH", "星桥样本"), ("600411.SH", "星桥乙号")][i % 2]
        time = ["09:35", "10:57", "13:05", "14:57"][i % 4]
        a = save(
            kind="fill",
            symbol=symbol,
            name=name,
            at=str(start) + "T" + time,
            side="buy",
            price=10,
            quantity=100,
            fee=None if i == 4 else 1.0,
        )
        b = save(
            kind="fill",
            symbol=symbol,
            name=name,
            at=str(start + timedelta(days=1)) + "T14:00",
            side="sell",
            price=9 + i % 3,
            quantity=100,
            fee=0.0,
        )
        if i == 5:
            continue
        for seq in [a, b]:
            save(
                kind="review",
                seq=seq,
                note="核对每轮执行",
                discipline=["planned", "adapted", "unplanned"][i % 3],
                mistake="timing" if i % 4 == 1 else ("exit" if i % 3 else ""),
                thesis=["valid", "changed", "invalid", "unclear"][i % 4],
                success=i % 4 == 0,
            )


def attribution(d: Desk):
    d.register()
    seed_rounds(d)
    d.go("/trade?tab=reports")
    page = d.page
    d.btn("能力画像").click()
    d.btn("全部", page.get_by_role("group", name="画像时间范围")).click()
    profile = page.get_by_label("个人能力画像")
    d.see("共 12 轮", profile)
    d.see("有 1 轮缺少费用", profile)
    choose_option(page.get_by_label("场景分组"), "duration")
    d.see("隔日", profile)
    page.get_by_role("button", name=re.compile("时机判断.*轮")).first.click()
    group = page.get_by_label("画像依据")
    expect(group.locator("summary")).to_have_count(2)
    group.locator("summary").first.click()
    d.see("核对每轮执行", group)
    d.btn("复盘与更正", group).click()
    expect(page.get_by_label("加入交易错题")).to_have_attribute("data-select-value", "timing")
    page.get_by_role("textbox", name="个人复盘").fill("平仓后按原始记录纠正")
    d.btn("保存复盘").click()
    d.see("复盘已保存")
    d.btn("周期报告").click()
    d.see("时机判断 · 2 轮")
    group.locator("summary").first.click()
    d.see("平仓后按原始记录纠正")
    page.locator('[title="隐藏交易信息"]').first.click()
    d.see("交易信息已隐藏")
    expect(profile).to_have_count(0)
    page.locator('[title="显示交易信息"]').first.click()
    d.see("时机判断 · 2 轮")
    d.btn("模拟组合").click()
    d.btn("周期报告").click()
    d.see("周报")
    expect(profile).to_have_count(0)
    expect(d.btn("能力画像")).to_have_count(0)
    d.intact()

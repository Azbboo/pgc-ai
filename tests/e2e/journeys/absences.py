"""One member, two isolated sessions, a closed clock and no public market transport."""

import secrets

from desk import Desk
from playwright.sync_api import expect
from research import PEER


def return_summary(d: Desk):
    from datetime import UTC
    from unittest.mock import patch

    from app.domains.monitor import away, history, preferences
    from app.infra.redis_client import RedisRuntime
    from app.services import monitor_service
    from market_sample import DAY
    from timeline import ExchangeClock
    from timeline import session as hours
    from worker import rule_evaluator

    password = secrets.token_urlsafe(20)
    rt = RedisRuntime("")

    def now():
        return ExchangeClock.at.astimezone(UTC).replace(tzinfo=None)

    with (
        Desk(d.browser, d.web, d.db, d.admin, mobile=True) as phone,
        hours(d) as move,
        patch.object(preferences, "utcnow", now),
        patch.object(history, "utcnow", now),
        patch.object(away, "get_redis_runtime", return_value=rt),
        patch.object(monitor_service, "datetime", ExchangeClock),
    ):
        d.register(password=password)
        page = d.page
        move("14:42")
        page.get_by_role("tab", name="主线", exact=True).wait_for()
        page.keyboard.press("Control+k")
        page.locator('input[aria-label="搜索股票或功能"]').fill(PEER[:6])
        d.see("星桥乙号", page.locator("#palette-results"))
        page.keyboard.press("Enter")
        d.see("星桥乙号")
        page.get_by_role("tab", name="盯盘").first.click()
        d.click("用一句话设条件")
        phrase = page.get_by_label("描述提醒条件")
        phrase.fill("帮我盯住星桥乙号，股价涨到15元时提醒我")
        d.btn("填入").click()
        d.see("已填入下方")
        d.btn("添加提醒").click()
        d.see("已为星桥乙号添加盯盘提醒")
        move("14:49")
        d.btn("消息中心").click()
        d.btn("离席盯盘", d.dialog).click()
        d.btn("确认离席盯盘", d.dialog).wait_for()
        d.btn("确认离席盯盘", d.dialog).click()
        d.see("离席中", d.dialog)
        move("14:55")
        rt.set_json(
            "pgc:screener:last_sync:" + DAY,
            {
                "trade_date": DAY,
                "ts": ExchangeClock.at.timestamp(),
                "is_closed_final": False,
                "verified_symbols": [PEER],
            },
        )
        with (
            patch.object(rule_evaluator, "get_redis_runtime", return_value=rt),
            patch.object(rt, "publish_event") as push,
        ):
            run = rule_evaluator.evaluate_all_active_rules_from_latest_snapshot
            assert run(d.db, now_cn=ExchangeClock.at)["alerts_triggered"] >= 1
            published = [
                call.args[0] for call in push.call_args_list if call.args[0]["target_user_id"] == d.owner
            ]
            assert len(published) == 1 and not published[0]["interrupt"]
            assert not run(d.db, now_cn=ExchangeClock.at)["alerts_triggered"]
        move("14:58")
        phone.page.clock.set_fixed_time(ExchangeClock.at)
        phone.login(d.username, password)
        phone.btn("消息中心").click()
        phone.btn("我回来了").click()
        phone.see("离席摘要", phone.dialog)
        phone.page.set_viewport_size({"width": 320, "height": 568})
        phone.page.evaluate("document.documentElement.dataset.fontLevel='large'")
        phone.see("符合股价 ≥ 15.00 元", phone.dialog)
        phone.click("逐条查看检查时段")
        phone.click("分段明细")
        phone.see("缺检查 · 2 段", phone.dialog)
        phone.see("14:49:00 — 14:55:00", phone.dialog)
        phone.see("已核 · 1 段", phone.dialog)
        phone.see("星桥乙号", phone.dialog)
        phone.see("首个缺口从", phone.dialog)
        phone.see("1 / 3 段", phone.dialog)
        phone.see("符合股价 ≥ 15.00 元", phone.dialog)
        assert "14:45" not in phone.dialog.inner_text()
        for width in (320, 375, 390, 412):
            phone.page.set_viewport_size({"width": width, "height": 568})
            phone.page.evaluate("document.documentElement.dataset.fontLevel='large'")
            phone.intact()
            assert phone.dialog.evaluate(
                "el=>[...el.querySelectorAll('div,section')].every(d=>d.scrollWidth<=d.clientWidth+1)"
            )
        phone.page.set_viewport_size({"width": 320, "height": 568})
        phone.btn("已读", phone.dialog).click()
        phone.btn("结束回顾").click()
        phone.btn("离席盯盘").wait_for()
        d.btn("刷新个人提醒").click()
        d.btn("离席盯盘").wait_for()
        d.see("符合股价 ≥ 15.00 元", d.dialog)
        expect(d.dialog.get_by_role("button", name="已读", exact=True)).to_have_count(0)
        d.btn("查看离席历史").click()
        d.see("14:49:00", d.dialog)
        d.dialog.get_by_text("14:49:00", exact=False).click()
        d.see("离席期间共", d.dialog)
        d.click("逐条查看检查时段")
        d.click("分段明细")
        d.see("14:49:00 — 14:55:00", d.dialog)
        d.see("已核 · 1 段", d.dialog)
        d.intact()

"""One account, four points in a Shanghai session. The test clock never changes the host clock."""

from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect
from research import PEER, THESIS
from trades import CN, DecisionTime, ReminderTime, add_alert, plan

PRIOR = "2026-12-03"


@contextmanager
def pending(d: Desk):
    # Hold back daily bars and flows until after the close. Leave future, timestamped
    # opening records in storage so an accidental early read will fail the test.
    db = d.db
    names = ["market_pulse_daily", "daily_quotes", "stock_capital_flow_daily", "screener_daily_snapshot"]
    saved = []
    try:
        for table in names:
            db.execute(f"CREATE TABLE held_{table} AS SELECT * FROM {table} WHERE trade_date=?", [DAY])
            db.execute(f"DELETE FROM {table} WHERE trade_date=?", [DAY])
            saved.append(table)
        yield
    finally:
        db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=? AND symbol=?", [DAY, PEER])
        for table in saved:
            db.execute(f"INSERT INTO {table} SELECT * FROM held_{table}")
            db.execute(f"DROP TABLE held_{table}")


class ExchangeClock(datetime):
    at = DecisionTime.now(CN)

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz) if tz else cls.at.replace(tzinfo=None)


@contextmanager
def session(d: Desk):
    from app.domains.auction import history_query_service, pipeline_service
    from app.domains.market import minute_quotes, sessions
    from app.domains.monitor import discovery_feed
    from app.domains.review import auction_plans

    def local():
        return ExchangeClock.at

    def move(time: str):
        ExchangeClock.at = datetime.fromisoformat(DAY + "T" + time).replace(tzinfo=CN)
        d.page.clock.set_fixed_time(ExchangeClock.at)

    with (
        patch.object(sessions, "now_cn", local),
        patch.object(minute_quotes, "datetime", ExchangeClock),
        patch.object(discovery_feed, "datetime", ExchangeClock),
        patch.object(pipeline_service, "now_cn", local),
        patch.object(history_query_service, "now_cn", local),
        patch.object(auction_plans, "datetime", ExchangeClock),
    ):
        yield move


def prepare(d: Desk, *, remind=False):
    from app.domains.account import research_notes
    from app.domains.review import plan_versions
    from app.services import monitor_service

    with (
        patch.object(research_notes, "datetime", DecisionTime),
        patch.object(plan_versions, "datetime", DecisionTime),
        patch.object(monitor_service, "datetime", ReminderTime),
    ):
        plan(d, PRIOR)
        if remind:
            add_alert(d)


def intraday(d: Desk):
    from app.connectors.sync_meoz_daily import import_local_snapshot

    d.db.execute(
        """INSERT INTO screener_daily_snapshot
      (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
      VALUES (?,?,'星桥乙号',14.03,14.30,14.03,14.30,14.03,1.92,10000,0.01)""",
        [DAY, PEER],
    )
    ticks = [("09:30", 14.03), ("10:00", 14.25), ("10:01", 14.30), ("14:55", 15.43)]
    import_local_snapshot(
        d.db,
        {
            "intraday_vwap_bars": [
                dict(trade_date=DAY, symbol=PEER, minute_label=t, price=value, vwap_price=14.03)
                for t, value in ticks
            ]
        },
    )


def stages(d: Desk):
    d.register()
    page = d.page
    day = d.btn("总览交易日")
    header = page.locator("header.terminal-topbar")
    with session(d) as move:
        with pending(d):
            move("09:05")
            prepare(d)
            move("09:10")
            d.go("/")
            d.btn("今日总览").click()
            d.see("盘前 · 收盘快照", header)
            expect(day).to_have_text(PRIOR)
            d.see("35 家涨停")
            d.see(THESIS)
            page.get_by_role("link", name="核对竞价").click()
            d.click("对照计划")
            d.see("09:25 后核对")
            d.see("已核价 0/1")
            expect(page.get_by_text("09:25 定格", exact=True)).to_have_count(0)
            move("09:27")
            d.btn("刷新", page.locator("main")).click()
            d.see("09:25 已定格")
            d.see("已核价 1/1")
            d.see("14.03")
            d.see("在观察区间")
            page.locator("summary").filter(has_text="查看原计划").first.click()
            d.see("核对当日成交记录")
            d.btn("计划内 1").click()
            d.btn("计划外 3").wait_for()
            move("10:01")
            intraday(d)
            page.locator("details").get_by_role("button", name="星桥乙号").first.click()
            d.btn("进入看盘").click()
            d.btn("分时").click()
            d.see("早盘 · 行情快照", header)
            d.see(DAY + " 10:01")
            d.see("分时价 14.30")
            d.see("3 个观测点")
            expect(page.get_by_text("分时价 15.43")).to_have_count(0)
            d.intact()
        move("15:31")
        page.reload()
        d.btn("今日总览").click()
        d.see("盘后 · 收盘快照", header)
        expect(day).to_have_text(DAY)
        d.see("42 家涨停")
        for _ in range(2):
            d.see(THESIS)
            day.click()
            page.get_by_role("option", name=PRIOR, exact=True).click()
            d.see("仅回看")
            expect(page.get_by_text(THESIS, exact=False)).to_have_count(0)
            expect(page.get_by_text("我的待办")).to_have_count(0)
            expect(header.locator("time").first).to_have_attribute("datetime", PRIOR)
            d.btn("查看星桥材料当日成分").click()
            d.btn("查看星桥样本 " + PRIOR + " 走势").click()
            d.see("历史参照 · " + PRIOR, d.dialog)
            page.keyboard.press("Escape")
            d.dialog.wait_for(state="hidden")
            d.btn("结束回看并返回最新交易日").click()
            expect(day).to_have_text(DAY)
            expect(page.get_by_text("我的待办")).to_have_count(1)
        page.get_by_role("link", name="盘后复盘", exact=True).click()
        panel = page.locator("main")
        d.see("涨停 / 跌停", panel)
        d.see(DAY, panel)
        d.see("42 / 4", panel)
        d.intact()


def priorities(d: Desk):
    from app.domains.account import books
    from app.domains.monitor import preferences
    from app.domains.review import personal_trades as journal
    from market_sample import STOCK

    d.register()
    owner = d.owner
    new_book = books.BookChange(
        revision=0,
        event={"kind": "book", "market": "CN_A", "account_name": "测试账户", "portfolio": "成长组"},
    )
    key = books.save_book(d.db, owner, new_book)["books"][-1]["book_id"]
    event = {
        "kind": "fill",
        "symbol": STOCK,
        "name": "星桥样本",
        "side": "buy",
        "quantity": 100,
        "price": 10,
        "fee": 0,
        "at": DAY + "T10:15",
    }
    journal.load_journal(
        d.db, owner, "actual", journal.ChangeRequest(account="actual", revision=0, book_id=key, event=event)
    )
    preferences.change_preferences(
        d.db,
        owner,
        preferences.PreferenceChange(
            market="CN_A", revision=0, action="configure", settings={"single_limit": 60}
        ),
    )
    time = datetime.fromisoformat(DAY + "T15:32:00").replace(tzinfo=CN)

    def view(member: Desk):
        member.page.clock.set_fixed_time(time)
        member.go("/")
        member.btn("今日总览").click()
        member.page.get_by_role("region", name="发现与核验").wait_for()
        return member.page.get_by_role("region", name="我的待办")

    def order(member: Desk):
        return member.page.locator(
            "section[aria-label='我的待办'], section[aria-label='发现与核验']"
        ).evaluate_all("els=>els.map(el=>el.getAttribute('aria-label'))")

    board = view(d)
    d.see("先查风险", board)
    d.see("超过你设定的 60%", board)
    assert order(d)[0] == "我的待办"
    with Desk(d.browser, d.web, d.db, d.admin) as other:
        other.register()
        empty = view(other)
        other.see("还没有个人待办", empty)
        expect(empty.get_by_text("单股集中")).to_have_count(0)
        assert order(other)[0] == "发现与核验"
        d.click("单股集中", board)
        d.see("已定位到 星桥样本")
        d.see("个人纪律 · 全部真实组合")
        d.see("超过你设定的 60%")
        assert d.db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history WHERE user_id=?", [owner]) == 0
        other.intact()
        d.intact()

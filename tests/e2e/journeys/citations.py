"""Controlled response fixtures exercise real authorized tasks and browser selection."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from desk import Desk
from market_sample import DAY
from playwright.sync_api import expect
from selects import choose_option


def citations(d: Desk):
    from app.domains.research import billing, interpret, queue, workspace

    snapshot = {}

    async def answer(**kw):
        snapshot.update(json.loads(kw["messages"][-1]["content"]))
        return (
            json.dumps(
                {
                    "conclusion": "需复核两股差异[1,2]",
                    "reasons": ["第一项[1]"],
                    "counter": ["第二项【2】"],
                    "missing": [],
                    "citations": [1, 2],
                }
            ),
            12,
            28,
        )

    d.register()
    d.go("/research?symbol=600410.SH")
    p = d.page
    d.btn("深入研究").click()
    d.btn("解锁并调整对象").click()
    d.btn("添加股票").click()
    p.get_by_label("添加研究股票").fill("600411")
    d.btn("星桥乙号 600411").click()
    p.get_by_label("研究问题").fill("对比两股的量价分歧")
    with (
        patch.object(billing, "route", return_value=billing.Route("local", "fixture", "unused")),
        patch.object(interpret, "call_openai_chat_metered", side_effect=answer),
    ):
        choose_option(p.get_by_label("研究方式"), "platform")
        d.btn("核对范围与费用").click()
        p.get_by_role("button", name=re.compile("将草案上限填为")).click()
        d.btn("核对范围与费用").click()
        d.btn("确认并启动研究").click()
        d.btn("暂停").wait_for()
        key = parse_qs(urlsplit(p.url).query)["job"][0]
        row = workspace.get(d.db, d.owner, key)
        assert row["status"] == "queued" and row["authorized_cost"] > 0
        claim = queue.claim(d.db, row, queue.utcnow())
        with ThreadPoolExecutor(1) as pool:
            assert claim and pool.submit(queue.execute, d.db, claim).result()

    d.btn("刷新任务").click()
    ref = d.btn("查看材料 1、2")
    ref.click()
    box = p.get_by_role("region", name="本句引用")
    for item in snapshot["编号资料"][:2]:
        expect(box).to_contain_text(item["text"])
    d.btn("收起引用").click()
    expect(ref).to_have_attribute("aria-expanded", "false")
    aligned = p.get_by_role("button", name=re.compile("方向一致")).first
    aligned.click()
    expect(aligned).to_have_attribute("aria-pressed", "true")
    target = p.locator("li[data-research-symbols='600411.SH']").first
    target.scroll_into_view_if_needed()
    target.evaluate("""el=>{
        const r=document.createRange();
        r.selectNodeContents(el.lastChild);
        const s=window.getSelection();
        s.removeAllRanges();
        s.addRange(r);
    }""")
    d.btn("研究选中文字").click()
    expect(p.get_by_text("投研划词", exact=True)).to_be_visible()
    subjects = d.btn("解锁并调整对象").locator("..")
    expect(subjects).to_contain_text("600411")
    expect(subjects).not_to_contain_text("600410")
    expect(p.get_by_label("截止日", exact=True)).to_have_value(DAY)
    d.intact()


def interrupted(d: Desk):
    d.register()
    d.go("/agent?mode=advisor&symbol=600410.SH")
    p = d.page
    q = p.get_by_label("向交易参谋提问")
    path = "**/trading-agent/chat/stream"
    broken = 'event: delta\ndata: {"text":"中断前的消息"}\n\n'
    p.route(path, lambda r: r.fulfill(status=200, content_type="text/event-stream", body=broken))
    q.fill("请对比最新的日线")
    d.btn("发送").click()
    d.see("此段不会带入研究")
    expect(p.get_by_role("button", name="复制结论", exact=True)).to_have_count(0)
    p.unroute(path)
    q.fill("结合市场收盘补查反证")
    d.btn("发送").click()
    expect(p.get_by_role("button", name="复制结论", exact=True)).to_have_count(1)
    d.btn("转为研究任务").click()
    expect(p.get_by_label("研究问题")).to_have_value("结合市场收盘补查反证")
    background = p.get_by_label("引用片段").input_value()
    assert "中断前的消息" not in background and "规则核验" in background
    d.intact()

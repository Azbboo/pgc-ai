"""Invitation, trial membership and per-member private quick-note isolation. Run last (closes registration)."""

from desk import Desk
from playwright.sync_api import expect
from research import PEER, THESIS
from selects import choose_option


def issue(d: Desk):
    d.login("journey_admin", d.admin)
    page = d.page
    d.go("/admin/membership")
    d.btn("兑换码与邀请码").click()
    gift = page.get_by_role("checkbox", name="赠送体验")
    gift.check()
    choose_option(page.get_by_label("注册赠送时长"), "14")
    save = d.btn("保存赠送设置")
    if save.is_enabled():
        save.click()
        d.see("已开启注册赠送")
    d.btn("批量生成卡密").click()
    choose_option(d.dialog.get_by_label("卡密类型"), "INVITE")
    d.dialog.get_by_label("生成张数").fill("3")
    d.btn("立即生成", d.dialog).click()
    d.btn("我已保存", d.dialog).wait_for()
    codes = [x.strip() for x in d.dialog.locator("div[class='py-0.5']").all_inner_texts()]
    d.btn("我已保存", d.dialog).click()
    assert len(set(codes)) == 3 and all(codes)
    d.go("/admin/ops")
    choose_option(page.get_by_label("注册准入模式"), "invite_only")
    d.btn("保存访问设置").click()
    d.see("访问设置已保存")
    return codes


def open_quick_notes(who: Desk):
    who.go("/?symbol=" + PEER)
    toggle = who.page.get_by_role("button", name="个股便签", exact=False).first
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()


def invite(d: Desk):
    codes = issue(d)

    def session():
        return Desk(d.browser, d.web, d.db, d.admin)

    with session() as author, session() as reader, session() as other:
        for who, invitation in zip([author, reader, other], codes, strict=True):
            who.register(invitation)
            who.go("/account?tab=membership")
            who.see("注册体验")
        with session() as reused:
            reused.submit_registration(codes[0])
            reused.see("邀请码无效")
            assert reused.page.url.endswith("/register")
        # Legacy /research?symbol=... redirects cleanly to /?symbol=...
        author.go("/research?symbol=" + PEER)
        assert author.page.url.endswith("/?symbol=" + PEER)
        open_quick_notes(author)
        author.page.get_by_label("个股快捷便签内容").fill(THESIS)
        author.btn("记一条").click()
        author.see(THESIS)
        open_quick_notes(reader)
        expect(reader.page.get_by_text(THESIS)).to_have_count(0)
        open_quick_notes(other)
        expect(other.page.get_by_text(THESIS)).to_have_count(0)
        author.go("/trade?tab=plan")
        author.see("今日预案")
        reader.intact()

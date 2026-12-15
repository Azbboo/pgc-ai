"""Invitation, trial, private archive and selective share. Run last (closes registration)."""

from desk import Desk
from playwright.sync_api import expect
from research import PEER, THESIS, TITLE, write_note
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


def inbox(who: Desk):
    who.go("/research")
    who.btn("圈内分享").click()
    who.btn("指定给我").click()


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
        author.go("/research?symbol=" + PEER)
        write_note(author)
        author.btn("分享摘要").click()
        author.page.get_by_label("成员用户名").fill(reader.username)
        author.page.get_by_label("分享标题").fill("核对公开材料")
        author.page.get_by_label("分享摘要内容").fill("只核对公开的业务进展，下一次披露后再看。")
        author.btn("预览摘要").click()
        author.btn("确认分享给指定成员").click()
        author.btn("撤回分享").wait_for()
        inbox(reader)
        reader.see("核对公开材料")
        for private in [THESIS, TITLE]:
            expect(reader.page.get_by_text(private)).to_have_count(0)
        empty = "暂时没有指定给你的摘要。"
        inbox(other)
        other.see(empty)
        expect(other.page.get_by_text("核对公开材料")).to_have_count(0)
        author.btn("撤回分享").click()
        author.btn("分享摘要").wait_for()
        expect(reader.page.get_by_text(empty)).to_be_visible(timeout=23000)
        expect(reader.page.get_by_text("核对公开材料")).to_have_count(0)
        reader.intact()

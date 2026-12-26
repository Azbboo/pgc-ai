"""Browser helpers shared by the desktop and touch journeys. Use the UI to create each fresh member."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from isolated import HOST
from playwright.sync_api import Browser, Locator, Page, TimeoutError as PlaywrightTimeoutError, expect


@dataclass
class Desk:
    browser: Browser
    web: str
    db: Any
    admin: str
    mobile: bool = False
    allow_install: bool = False

    def __enter__(self):
        self.errors: list[str] = []
        self.context = self.browser.new_context(
            viewport={"width": 390, "height": 844} if self.mobile else {"width": 1440, "height": 900},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            has_touch=self.mobile,
            service_workers="allow" if self.allow_install else "block",
        )
        self.context.set_default_timeout(10000)
        self.context.route(
            "**/*",
            lambda route: (
                route.continue_() if urlsplit(route.request.url).hostname == HOST else route.abort()
            ),
        )
        self.open()
        return self

    def open(self):
        self.page: Page = self.context.new_page()
        self.page.on("websocket", self.socket_opened)
        self.page.on("pageerror", lambda err: self.errors.append(type(err).__name__))

    def socket_opened(self, socket):
        url = urlsplit(socket.url)
        if url.hostname != HOST or url.query or url.username or url.password:
            self.errors.append("Unexpected socket address")

    def __exit__(self, exc, value, trace):
        self.context.close()
        if not exc:
            assert not self.errors, self.errors

    def go(self, path):
        self.page.goto(self.web + path, wait_until="domcontentloaded")

    def btn(self, label, scope: Locator | None = None) -> Locator:
        return (scope or self.page).get_by_role("button", name=label, exact=True).first

    def click(self, label, scope: Locator | None = None):
        (scope or self.page).get_by_text(label, exact=True).first.click()

    def see(self, label, scope: Locator | None = None):
        expect((scope or self.page).get_by_text(label, exact=False).first).to_be_visible()

    @property
    def dialog(self):
        return self.page.get_by_role("dialog").last

    def intact(self):
        body = self.page.locator("body").inner_text()
        assert not re.search(r"\b(NaN|Infinity|undefined)\b|\[object Object\]", body)
        assert self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")

    def login(self, name: str, password: str):
        self.go("/login")
        self.page.get_by_placeholder("输入用户名").fill(name)
        self.page.get_by_placeholder("输入密码").fill(password)
        self.btn("登录").click()
        self.page.wait_for_url(self.web + "/")
        self.username = name

    def submit_registration(self, invitation: str = "", *, password: str | None = None):
        self.username = "check_" + secrets.token_hex(6)
        self.go("/register")
        self.page.get_by_placeholder("3~32 位字母、数字或下划线").fill(self.username)
        self.page.get_by_placeholder("至少 6 位，可用字母和数字").fill(password or secrets.token_urlsafe(20))
        if invitation:
            self.page.locator("input[name=invite_code]").fill(invitation)
        self.see("该用户名可以使用")
        self.btn("注册并进入工作台").click()

    def dismiss_onboarding(self, timeout_ms: int = 3000) -> bool:
        """Dismiss FirstLoginOnboarding / WorkbenchCalibrateModal overlay if shown."""
        onboarding = self.page.get_by_role("dialog", name="欢迎使用 PGC 看盘台")
        skip_btn = onboarding.get_by_role("button", name="跳过引导", exact=True)
        try:
            skip_btn.wait_for(state="visible", timeout=timeout_ms)
            skip_btn.click()
            onboarding.wait_for(state="hidden", timeout=timeout_ms)
            return True
        except PlaywrightTimeoutError:
            return False

    def register(self, invitation: str = "", *, password: str | None = None, dismiss_onboarding: bool = True):
        self.submit_registration(invitation, password=password)
        self.page.wait_for_url(self.web + "/")
        if dismiss_onboarding:
            self.page.wait_for_function(
                "() => document.documentElement.getAttribute('data-terminal-ready') === '1'"
            )
            self.dismiss_onboarding()

    @property
    def owner(self) -> str:
        value = self.db.fetch_scalar("SELECT user_id FROM users WHERE username=?", [self.username])
        assert value
        return str(value)

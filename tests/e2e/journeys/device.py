"""Q101. Chromium install metadata, device permission and an offline navigation with no personal cache."""

from desk import Desk
from playwright.sync_api import expect


def device(d: Desk):
    page = d.page
    # Keep both the permission prompt and OS delivery entirely in this test context.
    page.add_init_script("""(() => {
        Object.defineProperty(Notification, "permission", {configurable:true, get:()=>"default"});
        window.noticeRequests = 0;
        Notification.requestPermission = async () => {window.noticeRequests++; return "denied";};
    })()""")
    d.register()
    page.wait_for_function("!!navigator.serviceWorker.controller")
    manifest = d.context.request.get(d.web + "/manifest.webmanifest").json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/"
    assert {icon["sizes"] for icon in manifest["icons"]} >= {"192x192", "512x512"}
    for size in [180, 192, 512]:
        icon = d.context.request.get(d.web + "/workspace-icon/" + str(size))
        assert icon.ok and icon.headers["content-type"].startswith("image/png")
        assert int.from_bytes(icon.body()[16:20], "big") == size
        assert int.from_bytes(icon.body()[20:24], "big") == size

    d.btn("消息中心").tap()
    d.btn("偏好").tap()
    checkbox = page.get_by_role("checkbox", name="系统通知", exact=True)
    expect(checkbox).not_to_be_checked()
    assert page.evaluate("window.noticeRequests") == 0
    checkbox.tap()
    d.see("通知已被拦截")
    expect(checkbox).not_to_be_checked()
    assert page.evaluate("window.noticeRequests") == 1
    d.btn("保存提醒偏好").tap()
    expect(checkbox).to_have_count(0)
    d.see("盯盘提醒")
    d.btn("关闭消息中心").tap()
    delivery(d)
    assert page.evaluate("async()=>await caches.keys()") == []
    d.context.set_offline(True)
    try:
        d.go("/trade?tab=plans")
        d.see("暂时无法连接工作台")
        text = page.locator("body").inner_text()
        assert "600410" not in text and d.username not in text
    finally:
        d.context.set_offline(False)
    d.click("重新连接")
    d.btn("消息中心").wait_for()
    assert page.url == d.web + "/trade?tab=plans"
    d.intact()


def delivery(d: Desk):
    # Chromium reports the initial registration URL on a client even after
    # in-app market switches. Route by window ID and a disposable ticket.
    page = d.page
    d.btn("美股").click()
    page.wait_for_url("**/us/options*")
    worker = d.context.service_workers[0]
    worker.evaluate("""() => {
        Object.defineProperty(WindowClient.prototype, "visibilityState", {get:()=>"hidden", configurable:true});
        self.testNotice = new Promise(resolve => {
            self.registration.showNotification = async (title, options) => resolve([title, options]);
        });
    }""")
    page.evaluate("""() => navigator.serviceWorker.controller.postMessage({
        kind:"inbox-notice", market:"US", ticket:crypto.randomUUID(), tag:"not-public"
    })""")
    title, options = worker.evaluate("""async() => Promise.race([
        self.testNotice,
        new Promise((_, reject) => setTimeout(() => reject("missing notice"), 3000))
    ])""")
    assert title == "盯盘提醒" and options["body"] == "工作台里有一项待核对的个人提醒。"
    assert not options.get("tag") and options["silent"]
    assert set(options["data"]) == {"client", "market", "ticket"}
    assert options["data"]["market"] == "US"
    assert worker.evaluate("async id => !!(await self.clients.get(id))", options["data"]["client"])

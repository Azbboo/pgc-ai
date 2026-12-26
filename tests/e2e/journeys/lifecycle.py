"""Q99. Repeat in-app navigation without a reload. Count active resources, never traffic contents."""

import os

from desk import Desk
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

PROBES = r"""(() => {
  const active = {sockets:0, channels:0, resize:0, intersect:0, mutations:0};
  for (const [api, key] of [['ResizeObserver','resize'], ['IntersectionObserver','intersect'], ['MutationObserver','mutations']]) {
    const Type = window[api];
    window[api] = class extends Type {
      tracked = new WeakSet();
      count = 0;
      observe(target, ...args) {
        super.observe(target, ...args);
        if (this.tracked.has(target)) return;
        this.tracked.add(target);
        if (!this.count++) active[key]++;
      }
      disconnect() {
        super.disconnect();
        if (this.count) active[key]--;
        this.count = 0;
        this.tracked = new WeakSet();
      }
      unobserve(target) {
        super.unobserve(target);
        if (this.tracked.delete(target) && !--this.count) active[key]--;
      }
    };
  }
  const timers = new Set(), nativeInterval = window.setInterval.bind(window);
  window.setInterval = (...args) => {
    const id = nativeInterval(...args);
    timers.add(id);
    return id;
  };
  for (const name of ['clearInterval','clearTimeout']) {
    const native = window[name].bind(window);
    window[name] = id => {timers.delete(id); native(id);};
  }
  const socketChannels = {};
  const seenChannels = new Set();
  const normalizeChannel = raw => {
    try { return new URL(String(raw || ''), location.href).pathname.replace(/\/+$/, '') || '/'; }
    catch { return String(raw || '').split(/[?#]/)[0].replace(/\/+$/, '') || '/'; }
  };
  window.WebSocket = class extends window.WebSocket {
    constructor(url, ...args) {
      super(url, ...args);
      const ch = normalizeChannel(url);
      active.sockets++;
      seenChannels.add(ch);
      socketChannels[ch] = (socketChannels[ch] || 0) + 1;
      this.addEventListener('close', () => {
        active.sockets--;
        if (socketChannels[ch] > 1) socketChannels[ch]--;
        else delete socketChannels[ch];
      }, {once:true});
    }
  };
  window.BroadcastChannel = class extends window.BroadcastChannel {
    alive = true;
    constructor(...args) { super(...args); active.channels++; }
    close() {
      if (this.alive) active.channels--;
      this.alive = false;
      super.close();
    }
  };
  window.pageResources = () => {
    const vals = Object.values(socketChannels);
    return {...active, socketChannels: {...socketChannels}, seenChannels: [...seenChannels],
      maxPerChannel: vals.length ? Math.max(...vals) : 0,
      timers: timers.size, canvas:document.querySelectorAll('canvas').length, dom:document.getElementsByTagName('*').length};
  };
})()"""


def cycles(d: Desk):
    page = d.page
    page.add_init_script(PROBES)
    d.register()
    plot = page.locator('section[aria-label="行情图"] canvas').first
    plot.wait_for()
    # Dismiss FirstLoginOnboarding / WorkbenchCalibrateModal before driving navigation clicks.
    onboarding = page.get_by_role("dialog", name="欢迎使用 PGC 看盘台")
    skip_onboarding = onboarding.get_by_role("button", name="跳过引导", exact=True)
    try:
        skip_onboarding.wait_for(state="visible", timeout=3000)
        skip_onboarding.click()
        onboarding.wait_for(state="hidden", timeout=3000)
    except PlaywrightTimeoutError:
        pass
    origin = page.evaluate("performance.timeOrigin")

    def jump(path):
        deck = page.locator(".pgc-flight-deck")
        link = deck.locator(f'nav[aria-label="交易日作战导航"] a[href="{path}"]')
        if not link.count():
            link = deck.locator(f'[role="group"] a[href="{path}"]')
        if not link.count():
            toolbox = deck.locator('button[aria-label="更多工具箱"]')
            if toolbox.get_attribute("aria-expanded") != "true":
                toolbox.click()
            link = deck.locator(f'a[href="{path}"]').first
        link.click()
        page.wait_for_function("path => location.pathname === path", arg=path.split("?")[0])
        page.wait_for_timeout(170)

    def check():
        # Give the outgoing connection's close event and the new chart's first draw a chance to arrive.
        plot.wait_for()
        page.wait_for_function("() => window.pageResources().sockets >= 1 && window.pageResources().maxPerChannel <= 1")
        page.wait_for_timeout(480)
        assert page.evaluate("performance.timeOrigin") == origin
        d.intact()
        counts = page.evaluate("window.pageResources()")
        assert counts["sockets"] >= 1 and counts["maxPerChannel"] <= 1 and counts["canvas"] > 0, counts
        assert all(c <= 1 for c in counts["socketChannels"].values()), counts
        assert "/ws/us/options" not in counts["socketChannels"], counts
        assert "/ws/us/options" not in counts.get("seenChannels", []), counts
        assert all(not ch.startswith("/ws/us/") for ch in counts["socketChannels"]), counts
        assert all(not ch.startswith("/ws/us/") for ch in counts.get("seenChannels", [])), counts
        return counts

    # The first round loads route chunks and framework observers. Compare
    # identical, warmed-up states and wait by locator, without retaining an element handle.
    check()
    baseline = None
    for _ in range(max(3, int(os.getenv("PGC_JOURNEY_ROUNDS", 3)))):
        for control in ["双图对比", "四宫格", "单图", "周K", "分时", "日K"]:
            d.btn(control).click()
            page.wait_for_timeout(110)
        for path in ["/theme", "/research", "/screener?mode=radar", "/agent", "/review", "/trade", "/review", "/"]:
            jump(path)
        after = check()
        if baseline is None:
            baseline = after
        for key in ("sockets", "channels", "resize", "intersect", "mutations", "canvas"):
            assert after[key] <= baseline[key], (key, baseline, after)
        assert after["timers"] <= baseline["timers"] + 1, (baseline, after)

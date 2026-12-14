"""Q99. Repeat in-app navigation without a reload. Count active resources, never traffic contents."""

import os

from desk import Desk

PROBES = """(() => {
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
  window.WebSocket = class extends window.WebSocket {
    constructor(...args) {
      super(...args);
      active.sockets++;
      this.addEventListener('close', () => active.sockets--, {once:true});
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
  window.pageResources = () => ({...active, timers: timers.size,
    canvas:document.querySelectorAll('canvas').length, dom:document.getElementsByTagName('*').length});
})()"""


def cycles(d: Desk):
    page = d.page
    page.add_init_script(PROBES)
    d.register()
    plot = page.locator('section[aria-label="行情图"] canvas').first
    plot.wait_for()
    origin = page.evaluate("performance.timeOrigin")

    def jump(path):
        deck = page.locator(".pgc-flight-deck")
        link = deck.locator(f'nav[aria-label="交易日作战导航"] a[href="{path}"]')
        if not link.count():
            link = deck.locator(f'[role="group"] a[href="{path}"]')
        link.click()
        page.wait_for_function("path => location.pathname === path", arg=path.split("?")[0])
        page.wait_for_timeout(170)

    def check():
        # Give the outgoing connection's close event and the new chart's first draw a chance to arrive.
        plot.wait_for()
        page.wait_for_function("() => window.pageResources().sockets === 1")
        page.wait_for_timeout(480)
        assert page.evaluate("performance.timeOrigin") == origin
        d.intact()
        counts = page.evaluate("window.pageResources()")
        assert counts["sockets"] == 1 and counts["canvas"] > 0, counts
        return counts

    # The first round loads route chunks and framework observers. Compare
    # identical, warmed-up states and wait by locator, without retaining an element handle.
    check()
    baseline = None
    for _ in range(max(3, int(os.getenv("PGC_JOURNEY_ROUNDS", 3)))):
        for control in ["双图对比", "四宫格", "单图", "周K", "分时", "日K"]:
            d.btn(control).click()
            page.wait_for_timeout(110)
        for path in ["/theme", "/research", "/screener?mode=radar", "/agent", "/review", "/trade", "/review"]:
            jump(path)
        d.btn("美股").click()
        page.wait_for_url("**/us/options*")
        for path in ["/us/stocks", "/us/lab", "/us/flow", "/us/review"]:
            jump(path)
        d.btn("A股").click()
        after = check()
        if baseline is None:
            baseline = after
        for key in ("sockets", "channels", "resize", "intersect", "mutations", "canvas"):
            assert after[key] <= baseline[key], (key, baseline, after)
        assert after["timers"] <= baseline["timers"] + 1, (baseline, after)

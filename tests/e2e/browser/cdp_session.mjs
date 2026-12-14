/** Page interactions and resource lifetimes for one isolated Chrome session. */
import fs from "node:fs";
import { setTimeout as delay } from "node:timers/promises";

const RESIZE_OBSERVER_INIT_SCRIPT = `
(() => {
  if (window.__pgcE2eHooksInstalled) return;
  window.__pgcE2eHooksInstalled = true;

  const NativeRO = window.ResizeObserver;
  const stats = {
    created: 0,
    activeObserved: 0,
    disconnected: 0,
  };
  const observedInstances = new WeakSet();

  if (typeof NativeRO === "function") {
    window.ResizeObserver = class PgcTrackedResizeObserver extends NativeRO {
      constructor(callback) {
        super(callback);
        stats.created += 1;
      }
      observe(target, options) {
        if (!observedInstances.has(this)) {
          observedInstances.add(this);
          stats.activeObserved += 1;
        }
        return super.observe(target, options);
      }
      disconnect() {
        if (observedInstances.has(this)) {
          observedInstances.delete(this);
          stats.activeObserved = Math.max(0, stats.activeObserved - 1);
          stats.disconnected += 1;
        }
        return super.disconnect();
      }
    };
  }
  window.__pgcResizeObserverStats = () => ({ ...stats });

  const nativeDialogCalls = [];
  for (const kind of ["alert", "confirm", "prompt"]) {
    const orig = window[kind];
    window[kind] = function (...args) {
      nativeDialogCalls.push({ kind, message: String(args[0] ?? ""), at: Date.now() });
      if (kind === "confirm") return true;
      if (kind === "prompt") return "";
      return undefined;
    };
    window[kind].__orig = orig;
  }
  window.__pgcNativeDialogCalls = () => [...nativeDialogCalls];
})();
`;

export class CdpSession {
  constructor(proc, ws, userDataDir, port) {
    this.proc = proc;
    this.ws = ws;
    this.userDataDir = userDataDir;
    this.port = port;
    this._nextId = 1;
    this._pending = new Map();
    this._eventListeners = new Map();
    this._closed = false;

    this.consoleErrors = [];
    this.pageErrors = [];
    this.webSockets = new Map();

    this.ws.addEventListener("message", (evt) => {
      let msg;
      try {
        msg = JSON.parse(typeof evt.data === "string" ? evt.data : evt.data.toString());
      } catch {
        return;
      }
      if (msg.id !== undefined) {
        const entry = this._pending.get(msg.id);
        if (entry) {
          this._pending.delete(msg.id);
          if (msg.error) {
            entry.reject(new Error(`CDP ${entry.method} failed: ${JSON.stringify(msg.error)}`));
          } else {
            entry.resolve(msg.result ?? {});
          }
        }
        return;
      }
      if (msg.method) {
        this._handleEvent(msg.method, msg.params ?? {});
      }
    });
  }

  _handleEvent(method, params) {
    if (method === "Runtime.consoleAPICalled" && params.type === "error") {
      const text = (params.args ?? [])
        .map((a) => a.value ?? a.description ?? a.type ?? "")
        .join(" ");
      this.consoleErrors.push({ source: "console.error", text, timestamp: Date.now() });
    } else if (method === "Log.entryAdded" && params.entry?.level === "error") {
      this.consoleErrors.push({
        source: `Log:${params.entry.source || "browser"}`,
        text: params.entry.text || "",
        timestamp: Date.now(),
      });
    } else if (method === "Console.messageAdded" && params.message?.level === "error") {
      this.consoleErrors.push({
        source: `Console:${params.message.source || "browser"}`,
        text: params.message.text || "",
        timestamp: Date.now(),
      });
    } else if (method === "Runtime.exceptionThrown") {
      const details = params.exceptionDetails ?? {};
      const desc = details.exception?.description || details.text || "Uncaught exception";
      this.pageErrors.push({ text: desc, timestamp: Date.now() });
    } else if (method === "Network.webSocketCreated") {
      this.webSockets.set(params.requestId, {
        requestId: params.requestId,
        url: params.url,
        open: true,
        createdAt: Date.now(),
        closedAt: null,
      });
    } else if (method === "Network.webSocketClosed") {
      const rec = this.webSockets.get(params.requestId);
      if (rec) {
        rec.open = false;
        rec.closedAt = Date.now();
      }
    } else if (method === "Page.frameNavigated" && !params.frame?.parentId) {
      // Full top-level document navigation destroys the previous document's WebSockets.
      // SPA router transitions emit Page.navigatedWithinDocument instead, preserving leak checks.
      const now = Date.now();
      for (const rec of this.webSockets.values()) {
        if (rec.open) {
          rec.open = false;
          rec.closedAt = now;
        }
      }
    }

    const listeners = this._eventListeners.get(method);
    if (listeners) {
      for (const fn of listeners) fn(params);
    }
  }

  on(method, fn) {
    if (!this._eventListeners.has(method)) {
      this._eventListeners.set(method, new Set());
    }
    this._eventListeners.get(method).add(fn);
    return () => this._eventListeners.get(method)?.delete(fn);
  }

  async send(method, params = {}, timeoutMs = 15000) {
    if (this._closed) throw new Error(`CDP session closed before ${method}`);
    const id = this._nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this._pending.delete(id);
        reject(new Error(`CDP timeout (${timeoutMs}ms) on ${method}`));
      }, timeoutMs);
      this._pending.set(id, {
        method,
        resolve: (val) => {
          clearTimeout(timer);
          resolve(val);
        },
        reject: (err) => {
          clearTimeout(timer);
          reject(err);
        },
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async initialize() {
    await this.send("Page.enable");
    await this.send("Runtime.enable");
    await this.send("Network.enable");
    await this.send("DOM.enable");
    await this.send("Console.enable");
    await this.send("Log.enable");
    await this.send("Page.addScriptToEvaluateOnNewDocument", {
      source: RESIZE_OBSERVER_INIT_SCRIPT,
    });
  }

  async setViewport(width, height) {
    await this.send("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await delay(180);
  }

  async navigate(url, settleMs = 1200) {
    let loaded = false;
    const off = this.on("Page.loadEventFired", () => {
      loaded = true;
    });
    try {
      await this.send("Page.navigate", { url }, 45000);
      const deadline = Date.now() + 45000;
      while (!loaded && Date.now() < deadline) {
        await delay(60);
      }
      await delay(settleMs);
    } finally {
      off();
    }
  }

  async evalJs(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      const desc = res.exceptionDetails.exception?.description || res.exceptionDetails.text;
      throw new Error(`Browser JS eval error: ${desc}`);
    }
    return res.result?.value;
  }

  async waitFor(predicateExpr, timeoutMs = 10000, pollMs = 150) {
    const deadline = Date.now() + timeoutMs;
    let lastError = null;
    while (Date.now() < deadline) {
      try {
        const ok = await this.evalJs(`Boolean((() => (${predicateExpr}))())`);
        if (ok) return true;
      } catch (err) {
        lastError = err;
      }
      await delay(pollMs);
    }
    throw new Error(
      `waitFor timed out after ${timeoutMs}ms for: ${predicateExpr}${lastError ? ` (${lastError.message})` : ""}`
    );
  }

  async clickBySelector(selector) {
    const point = await this.evalJs(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return null;
      el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return null;
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    })()`);
    if (!point) throw new Error(`No visible target: ${selector}`);
    await this.send("Input.dispatchMouseEvent", {type: "mouseMoved", ...point});
    for (const type of ["mousePressed", "mouseReleased"]) {
      await this.send("Input.dispatchMouseEvent", {type, button: "left", clickCount: 1, ...point});
    }
    await delay(150);
  }

  async clickByText(selector, textSubstring) {
    const clicked = await this.evalJs(`(() => {
      const nodes = Array.from(document.querySelectorAll(${JSON.stringify(selector)}));
      const target = nodes.find((el) => (el.innerText || el.textContent || "").includes(${JSON.stringify(textSubstring)}));
      if (!target) return false;
      target.scrollIntoView({ block: "center", inline: "center" });
      target.click();
      return true;
    })()`);
    if (!clicked) throw new Error(`Element not found matching ${selector} with text "${textSubstring}"`);
    await delay(200);
  }

  async clickDeepestByText(selector, textSubstring) {
    const clicked = await this.evalJs(`(() => {
      const nodes = Array.from(document.querySelectorAll(${JSON.stringify(selector)}))
        .filter((el) => {
          const txt = el.innerText || el.textContent || "";
          if (!txt.includes(${JSON.stringify(textSubstring)})) return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        });
      if (nodes.length === 0) return false;
      const leafMatches = nodes.filter(
        (el) => !nodes.some((other) => other !== el && el.contains(other))
      );
      const candidates = leafMatches.length > 0 ? leafMatches : nodes;
      const getDepth = (el) => {
        let d = 0;
        let cur = el;
        while (cur && cur.parentElement) {
          d += 1;
          cur = cur.parentElement;
        }
        return d;
      };
      candidates.sort((a, b) => {
        const ra = a.getBoundingClientRect();
        const rb = b.getBoundingClientRect();
        const areaDiff = ra.width * ra.height - rb.width * rb.height;
        if (Math.abs(areaDiff) > 1) return areaDiff;
        return getDepth(b) - getDepth(a);
      });
      const target = candidates[0];
      target.scrollIntoView({ block: "center", inline: "center" });
      target.click();
      return true;
    })()`);
    if (!clicked) throw new Error(`Deepest element not found matching ${selector} with text "${textSubstring}"`);
    await delay(200);
  }

  async typeIntoSelector(selector, value) {
    const ok = await this.evalJs(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      el.focus();
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(el, ${JSON.stringify(value)});
      else el.value = ${JSON.stringify(value)};
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    })()`);
    if (!ok) throw new Error(`Input element not found: ${selector}`);
    await delay(120);
  }

  async dispatchShortcut(key, modifiers = 0) {
    await this.send("Input.dispatchKeyEvent", {
      type: "keyDown",
      key,
      code: key.length === 1 ? `Key${key.toUpperCase()}` : key,
      modifiers,
    });
    await this.send("Input.dispatchKeyEvent", {
      type: "keyUp",
      key,
      code: key.length === 1 ? `Key${key.toUpperCase()}` : key,
      modifiers,
    });
    await delay(150);
  }

  clearErrors() {
    this.consoleErrors.length = 0;
    this.pageErrors.length = 0;
  }

  getOpenWebSockets({ ignoreHmr = true } = {}) {
    const all = Array.from(this.webSockets.values()).filter((w) => w.open);
    if (!ignoreHmr) return all;
    return all.filter((w) => !w.url.includes("/_next/webpack-hmr"));
  }

  async getResizeObserverStats() {
    return (await this.evalJs("window.__pgcResizeObserverStats ? window.__pgcResizeObserverStats() : null")) ?? {
      created: 0,
      activeObserved: 0,
      disconnected: 0,
    };
  }

  async getNativeDialogCalls() {
    return (await this.evalJs("window.__pgcNativeDialogCalls ? window.__pgcNativeDialogCalls() : []")) ?? [];
  }

  async close() {
    if (this._closed) return;
    this._closed = true;
    for (const entry of this._pending.values()) {
      entry.reject(new Error("CDP session closed"));
    }
    this._pending.clear();
    try {
      this.ws?.close();
    } catch {
      // ignore
    }
    if (this.proc && !this.proc.killed) {
      this.proc.kill("SIGTERM");
      await Promise.race([
        new Promise((r) => this.proc.once("exit", r)),
        delay(2000).then(() => {
          try {
            this.proc.kill("SIGKILL");
          } catch {
            // ignore
          }
        }),
      ]);
    }
    try {
      fs.rmSync(this.userDataDir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  }
}

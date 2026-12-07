#!/usr/bin/env node
/**
 * Zero-dependency Chrome DevTools Protocol (CDP) client for Node 24+.
 * Launches native Chrome in `--headless=new` mode and communicates via
 * Node's built-in `WebSocket` and `fetch`.
 */

import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";

export const DEFAULT_CHROME_BIN =
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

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

function makeScratchUserDataDir() {
  const baseRoot =
    process.env.PGC_E2E_TMP_ROOT ||
    path.join(os.homedir(), ".gemini", "antigravity", "scratch", "teamwork_tmp");
  fs.mkdirSync(baseRoot, { recursive: true });
  return fs.mkdtempSync(path.join(baseRoot, "pgc_chrome_"));
}

async function waitForDevToolsPort(proc, timeoutMs = 15000) {
  return new Promise((resolve, reject) => {
    let stderrBuf = "";
    let settled = false;

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error(`Timed out waiting for Chrome DevTools port. stderr:\n${stderrBuf}`));
      }
    }, timeoutMs);

    const onData = (chunk) => {
      stderrBuf += chunk.toString("utf8");
      const m = stderrBuf.match(/DevTools listening on (ws:\/\/127\.0\.0\.1:(\d+)\/[^\s]+)/);
      if (m && !settled) {
        settled = true;
        clearTimeout(timer);
        resolve({ browserWsUrl: m[1], port: Number(m[2]) });
      }
    };

    proc.stderr?.on("data", onData);
    proc.once("exit", (code, signal) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`Chrome exited prematurely (code=${code}, signal=${signal}):\n${stderrBuf}`));
      }
    });
  });
}

async function openPageWebSocketUrl(port) {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      if (res.ok) {
        const targets = await res.json();
        const page = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
        if (page) return page.webSocketDebuggerUrl;
      }
    } catch {
      // retry
    }
    await delay(100);
  }
  const createRes = await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" });
  if (!createRes.ok) {
    throw new Error(`Failed to acquire Chrome page target on port ${port}: ${createRes.status}`);
  }
  const created = await createRes.json();
  return created.webSocketDebuggerUrl;
}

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
    const clicked = await this.evalJs(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      el.scrollIntoView({ block: "center", inline: "center" });
      el.click();
      return true;
    })()`);
    if (!clicked) throw new Error(`Element not found for selector: ${selector}`);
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

export function buildChromeLaunchArgs({ userDataDir, width = 1440, height = 900 }) {
  return [
    "--headless=new",
    "--no-sandbox",
    "--use-mock-keychain",
    "--password-store=basic",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-background-networking",
    "--disable-default-apps",
    "--disable-extensions",
    "--no-service-autorun",
    "--metrics-recording-only",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--remote-debugging-port=0",
    `--user-data-dir=${userDataDir}`,
    `--window-size=${width},${height}`,
    "about:blank",
  ];
}

export async function launchHeadlessChrome({ width = 1440, height = 900 } = {}) {
  const chromeBin = process.env.PGC_E2E_CHROME_BIN || DEFAULT_CHROME_BIN;
  if (!fs.existsSync(chromeBin)) {
    throw new Error(`Chrome binary not found at: ${chromeBin}`);
  }

  const userDataDir = makeScratchUserDataDir();
  const args = buildChromeLaunchArgs({ userDataDir, width, height });

  const proc = spawn(chromeBin, args, { stdio: ["ignore", "pipe", "pipe"] });
  let session = null;
  try {
    const { port } = await waitForDevToolsPort(proc);
    const pageWsUrl = await openPageWebSocketUrl(port);
    const ws = new WebSocket(pageWsUrl);
    await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error("Timed out opening CDP WebSocket")), 10000);
      ws.addEventListener("open", () => {
        clearTimeout(t);
        resolve();
      });
      ws.addEventListener("error", (err) => {
        clearTimeout(t);
        reject(new Error(`CDP WebSocket error: ${err?.message || "unknown"}`));
      });
    });

    session = new CdpSession(proc, ws, userDataDir, port);
    await session.initialize();
    await session.setViewport(width, height);
    return session;
  } catch (err) {
    if (session) {
      await session.close();
    } else {
      try {
        proc.kill("SIGKILL");
      } catch {
        // ignore
      }
      fs.rmSync(userDataDir, { recursive: true, force: true });
    }
    throw err;
  }
}

if (import.meta.url === `file://${process.argv[1]}` && process.argv.includes("--self-test")) {
  const session = await launchHeadlessChrome();
  try {
    await session.navigate("about:blank", 200);
    const sum = await session.evalJs("1 + 2");
    const roStats = await session.evalJs(`(() => {
      const el = document.createElement("div");
      document.body.appendChild(el);
      const ro = new ResizeObserver(() => {});
      ro.observe(el);
      const mid = window.__pgcResizeObserverStats();
      ro.disconnect();
      const end = window.__pgcResizeObserverStats();
      return { mid, end };
    })()`);
    if (sum !== 3 || roStats.mid.activeObserved !== 1 || roStats.end.activeObserved !== 0) {
      throw new Error(`Unexpected CDP self-test result: sum=${sum}, roStats=${JSON.stringify(roStats)}`);
    }
    await session.evalJs(`(() => {
      window.__clicked = [];
      const outer = document.createElement("div");
      outer.style.width = "400px";
      outer.style.height = "200px";
      outer.onclick = () => window.__clicked.push("OUTER_DIV");
      const btn = document.createElement("button");
      btn.textContent = "NVDA 英伟达";
      btn.onclick = (e) => { e.stopPropagation(); window.__clicked.push("INNER_BTN"); };
      outer.appendChild(btn);
      document.body.appendChild(outer);
    })()`);
    await session.clickDeepestByText("button, [role='button'], tr, div", "NVDA");
    const clicked = await session.evalJs("window.__clicked");
    if (clicked.length !== 1 || clicked[0] !== "INNER_BTN") {
      throw new Error(`clickDeepestByText clicked wrong target: ${JSON.stringify(clicked)}`);
    }
    console.log(JSON.stringify({ ok: true, port: session.port, sum, roStats, clicked }));
  } finally {
    await session.close();
  }
}

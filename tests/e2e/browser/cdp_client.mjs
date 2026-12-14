#!/usr/bin/env node
/**
 * Zero-dependency Chrome DevTools Protocol (CDP) client for Node 24+.
 * Launches native Chrome in `--headless=new` mode and communicates via
 * Node's built-in `WebSocket` and `fetch`.
 */

import { CdpSession } from "./cdp_session.mjs";
export { CdpSession };
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";

export const DEFAULT_CHROME_BIN =
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

function makeScratchUserDataDir() {
  const baseRoot =
    process.env.PGC_E2E_TMP_ROOT ||
    os.tmpdir();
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

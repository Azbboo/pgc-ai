#!/usr/bin/env node
/**
 * Headless Chrome CDP E2E runner for PGC-AI A-share workstation & retired US route guards.
 * Usage:
 *   node tests/e2e/browser/run_browser_e2e.mjs --web-url http://127.0.0.1:13000 --api-url http://127.0.0.1:18000 [--scenario ALL|<name>] [--json-out report.json]
 */

import fs from "node:fs";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { launchHeadlessChrome } from "./cdp_client.mjs";
import {
  checkColorScheme,
  checkForbiddenTerms,
  checkNoLeaks,
  checkNoNaNOrUndefined,
  checkViewportOverflow,
} from "./checks.mjs";

const RETIRED_US_ROUTES = [
  "/us",
  "/us/options",
  "/us/flow",
  "/us/lab",
  "/us/stocks",
  "/us/review",
  "/admin/data/universe",
];

function parseArgs(argv) {
  const args = {
    webUrl: process.env.PGC_E2E_WEB_URL || "http://127.0.0.1:13000",
    apiUrl: process.env.PGC_E2E_API_URL || "http://127.0.0.1:18000",
    scenario: "ALL",
    jsonOut: "",
  };
  for (let i = 2; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--web-url" && argv[i + 1]) {
      args.webUrl = argv[++i].replace(/\/$/, "");
    } else if (flag === "--api-url" && argv[i + 1]) {
      args.apiUrl = argv[++i].replace(/\/$/, "");
    } else if (flag === "--scenario" && argv[i + 1]) {
      args.scenario = argv[++i];
    } else if (flag === "--json-out" && argv[i + 1]) {
      args.jsonOut = argv[++i];
    } else if (flag === "--help" || flag === "-h") {
      args.help = true;
    }
  }
  return args;
}

async function scenarioRetiredUsRoutes404(session, { webUrl }) {
  session.clearErrors();
  const statuses = {};
  for (const route of RETIRED_US_ROUTES) {
    const res = await fetch(`${webUrl}${route}`, { redirect: "manual" });
    statuses[route] = res.status;
    if (res.status !== 404) {
      throw new Error(`Expected retired frontend route ${route} to return 404, got ${res.status}`);
    }
  }

  await session.navigate(`${webUrl}/`, 1000);
  await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);
  await checkNoLeaks(session, {
    maxOpenWs: 2,
    maxPerChannel: 1,
    forbidUsWs: true,
    contextLabel: "retired_us_routes_404",
  });
  return { statuses };
}

async function scenarioMarketSwitchAndAShareRegression(session, { webUrl }) {
  session.clearErrors();

  // 1. Verify all 6 core A-share views render cleanly without overflow or forbidden terms
  for (const route of ["/", "/theme", "/screener", "/agent", "/review", "/trade"]) {
    await session.navigate(`${webUrl}${route}`, 900);
    await session.waitFor(`(document.body.innerText || "").trim().length > 40`, 8000);
    await checkViewportOverflow(session, undefined, `ashare_${route}`);
    await checkNoNaNOrUndefined(session, `ashare_${route}`);
    await checkForbiddenTerms(session, "cn_a", `ashare_${route}`);
  }

  // 1b. Verify all retired A-share routes return strict same-origin HTTP 307 redirects
  for (const [oldPath, expectedLocation] of [
    ["/plan?symbol=600519.SH", "/trade?tab=plan&symbol=600519.SH"],
    ["/plan?view=review&symbol=600519.SH", "/review?tab=plan&symbol=600519.SH"],
    ["/trade?tab=plans&focusPlan=p2", "/trade?tab=plan&focusPlan=p2"],
    ["/echelon?tab=safety", "/theme?panel=echelon&tab=safety"],
    ["/atlas?track=humanoid_robot", "/theme?panel=atlas&track=humanoid_robot"],
    ["/intel?tab=kol", "/agent?tab=kol"],
    ["/agent?mode=brief&symbol=600519.SH", "/agent?tab=briefs&symbol=600519.SH"],
    ["/review?tab=clips&day=2026-12-25", "/review?day=2026-12-25"],
    ["/research?symbol=600519.SH", "/?symbol=600519.SH"],
    ["/replay?symbol=600519.SH", "/?symbol=600519.SH"],
  ]) {
    const res = await fetch(`${webUrl}${oldPath}`, { redirect: "manual" });
    if (res.status !== 307) {
      throw new Error(`Expected HTTP 307 redirect for ${oldPath}, got ${res.status}`);
    }
    const loc = res.headers.get("location") || "";
    const sameOrigin = loc === expectedLocation || loc === `${webUrl}${expectedLocation}`;
    if (!sameOrigin) {
      throw new Error(`Expected same-origin 307 ${oldPath} -> ${expectedLocation}, got ${loc}`);
    }
  }

  // 2. On '/', test ⌘K finds A-share stock 600519 and retired US switcher is absent
  await session.navigate(`${webUrl}/`, 1000);
  await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);
  const hasUsToggle = await session.evalJs(`Array.from(document.querySelectorAll("header button")).some(
    (b) => (b.innerText || "").trim() === "美股"
  )`);
  if (hasUsToggle) {
    throw new Error("Retired US market toggle button is still present in header");
  }

  await session.clickBySelector('header button[aria-label="搜索股票或功能"]');
  await session.waitFor(`document.querySelector('[role="dialog"] input') !== null`, 15000);
  await delay(150);
  await session.typeIntoSelector('[role="dialog"] input', "600519");
  try {
    await session.waitFor(
      `(document.querySelector('[role="dialog"]')?.innerText || "").includes("600519")`,
      12000
    );
  } catch (err) {
    const diag = await session.evalJs(`(() => {
      const dlg = document.querySelector('[role="dialog"]');
      const inp = dlg ? dlg.querySelector('input') : null;
      return {
        hasDialog: Boolean(dlg),
        inputValue: inp ? inp.value : null,
        dialogText: dlg ? (dlg.innerText || "").slice(0, 300) : null,
      };
    })()`);
    throw new Error(
      `${err instanceof Error ? err.message : String(err)} | diag=${JSON.stringify({ ...diag, consoleErrors: session.consoleErrors.slice(0, 5) })}`
    );
  }
  await session.dispatchShortcut("Escape");
  await delay(250);

  await checkNoLeaks(session, {
    maxOpenWs: 2,
    maxPerChannel: 1,
    forbidUsWs: true,
    contextLabel: "ashare_regression_final",
  });

  return { ok: true };
}

async function scenarioColorToggleAndTerminology(session, { webUrl }) {
  session.clearErrors();
  await session.navigate(`${webUrl}/`, 1300);
  await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);

  // Verify default red-up scheme
  const initialColor = await checkColorScheme(session, "red-up", "default_red_up");

  // Open SettingsModal via avatar menu in TopWorkstationBar
  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("header button"));
    const menuTriggers = btns.filter((b) => (b.innerText || "").includes("登录") || (b.innerText || "").includes("E2E") || (b.innerText || "").includes("trader"));
    (menuTriggers[0] || btns[btns.length - 1]).click();
  })()`);
  await session.waitFor(
    `Array.from(document.querySelectorAll("button")).some((b) => (b.innerText || "").includes("设置"))`,
    8000
  );
  await session.clickByText("button", "设置");
  await session.waitFor(`document.querySelector('[role="dialog"]') !== null`, 15000);

  // Toggle color scheme to green-up
  await session.clickByText('[role="dialog"] button', "绿涨红跌");
  await delay(400);
  const toggledColor = await checkColorScheme(session, "green-up", "toggled_green_up");

  // Close SettingsModal before main-UI forbidden word checks
  await session.dispatchShortcut("Escape");
  await delay(250);

  // Verify green-up persists across A-share route transitions and check terminology & overflow
  for (const route of ["/screener", "/theme", "/review", "/"]) {
    await session.navigate(`${webUrl}${route}`, 1000);
    await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);
    await checkColorScheme(session, "green-up", `persisted_${route}`);
    await checkNoNaNOrUndefined(session, `traverse_${route}`);
    await checkForbiddenTerms(session, "cn_a", `traverse_${route}`);
    await checkViewportOverflow(session, [{ width: 1440, height: 900 }], `traverse_${route}`);
  }

  // Restore red-up on '/' before testing SPA unmount cleanup
  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("header button"));
    const trigger = btns.find((b) => (b.innerText || "").includes("登录") || (b.innerText || "").includes("E2E") || (b.innerText || "").includes("trader")) || btns[btns.length - 1];
    trigger.click();
  })()`);
  await session.waitFor(
    `Array.from(document.querySelectorAll("button")).some((b) => (b.innerText || "").includes("设置"))`,
    8000
  );
  await session.clickByText("button", "设置");
  await session.waitFor(`document.querySelector('[role="dialog"]') !== null`, 15000);
  await session.clickByText('[role="dialog"] button', "红涨绿跌");
  await session.dispatchShortcut("Escape");
  await delay(300);

  // Capture ResizeObserver baseline on '/' then SPA-navigate to '/review' and back
  const baselineRo = await session.getResizeObserverStats();
  await session.evalJs(`(() => {
    const link = document.querySelector('a[href="/review"]');
    if (link) link.click();
  })()`);
  await session.waitFor(`window.location.pathname === "/review"`, 10000);
  await delay(500);
  await session.evalJs(`(() => {
    const link = document.querySelector('a[href="/"]');
    if (link) link.click();
  })()`);
  await session.waitFor(`window.location.pathname === "/"`, 10000);
  await delay(700);

  await checkNoNaNOrUndefined(session, "spa_return_cn_a");
  await checkForbiddenTerms(session, "cn_a", "spa_return_cn_a");
  await checkViewportOverflow(session, [{ width: 1440, height: 900 }], "spa_return_cn_a");

  const finalRo = await session.getResizeObserverStats();
  if (baselineRo.activeObserved > 0 && finalRo.disconnected <= baselineRo.disconnected) {
    throw new Error(
      `Expected ResizeObserver disconnect() calls during SPA route cycle: baseline=${JSON.stringify(baselineRo)}, final=${JSON.stringify(finalRo)}`
    );
  }

  await checkNoLeaks(session, {
    maxOpenWs: 2,
    maxPerChannel: 1,
    forbidUsWs: true,
    maxActiveResizeObservers: Math.max(2, baselineRo.activeObserved + 2),
    contextLabel: "color_toggle_and_terminology_final",
  });

  return { initialColor, toggledColor, baselineRo, finalRo };
}

const SCENARIOS = {
  retired_us_routes_404: scenarioRetiredUsRoutes404,
  market_switch_and_ashare_regression: scenarioMarketSwitchAndAShareRegression,
  color_toggle_and_terminology: scenarioColorToggleAndTerminology,
};

async function main() {
  const args = parseArgs(process.argv);
  if (args.help) {
    console.log(
      `Usage: node tests/e2e/browser/run_browser_e2e.mjs [--web-url URL] [--api-url URL] [--scenario ALL|${Object.keys(SCENARIOS).join("|")}] [--json-out FILE]`
    );
    process.exit(0);
  }
  const selectedNames =
    args.scenario === "ALL" ? Object.keys(SCENARIOS) : [args.scenario];

  for (const name of selectedNames) {
    if (!SCENARIOS[name]) {
      console.error(`Unknown scenario "${name}". Available: ${Object.keys(SCENARIOS).join(", ")}`);
      process.exit(2);
    }
  }

  const results = [];
  let failed = 0;

  for (const name of selectedNames) {
    const session = await launchHeadlessChrome({ width: 1440, height: 900 });
    const startedAt = Date.now();
    try {
      const detail = await SCENARIOS[name](session, {
        webUrl: args.webUrl,
        apiUrl: args.apiUrl,
      });
      results.push({
        scenario: name,
        status: "passed",
        durationMs: Date.now() - startedAt,
        detail,
      });
    } catch (err) {
      failed += 1;
      results.push({
        scenario: name,
        status: "failed",
        durationMs: Date.now() - startedAt,
        error: err instanceof Error ? err.message : String(err),
      });
    } finally {
      await session.close();
    }
  }

  const summary = {
    webUrl: args.webUrl,
    apiUrl: args.apiUrl,
    total: results.length,
    passed: results.length - failed,
    failed,
    results,
  };

  if (args.jsonOut) {
    fs.mkdirSync(path.dirname(path.resolve(args.jsonOut)), { recursive: true });
    fs.writeFileSync(args.jsonOut, JSON.stringify(summary, null, 2), "utf8");
  }

  console.log(JSON.stringify(summary, null, 2));
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
